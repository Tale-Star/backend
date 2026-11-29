"""Image adapter backed by a resident ComfyUI process."""

from __future__ import annotations

import io
import json
import logging
import secrets
from http.client import HTTPException
from time import monotonic, sleep
from typing import Any
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from uuid import UUID

from PIL import Image

from app.generative_media.application.generation_ports import GeneratedMedia
from app.generative_media.domain.generation_policy import IMAGE_NEGATIVE_PROMPT
from app.generative_media.infrastructure.model_assets import get_lora_asset
from app.generative_media.infrastructure.style_profiles import StyleProfileRegistry
from app.generative_media.infrastructure.zimage_prompt import ZImagePromptBuilder
from app.shared.config.settings import Settings

logger = logging.getLogger(__name__)

PREVIEW_NODE = "9"
SAMPLER_NODE = "64"


def build_comfyui_workflow(
    settings: Settings,
    prompt: str,
    seed: int,
    lora_name: str | None,
    lora_scale: float,
    negative_prompt: str = IMAGE_NEGATIVE_PROMPT,
) -> dict[str, Any]:
    """Build BUMBI's reachable API graph with Tale Star's prompt and style inputs."""
    # Stable node IDs let ComfyUI keep loaders and unchanged conditioning cached.
    model, clip = (["73", 0], ["73", 1]) if lora_name else (["69", 0], ["71", 0])
    workflow = {
        "69": {
            "class_type": "UNETLoader",
            "inputs": {"unet_name": settings.comfyui_unet_name, "weight_dtype": "default"},
        },
        "71": {
            "class_type": "CLIPLoader",
            "inputs": {
                "clip_name": settings.comfyui_clip_name,
                "type": "lumina2",
                "device": "default",
            },
        },
        "70": {"class_type": "VAELoader", "inputs": {"vae_name": settings.comfyui_vae_name}},
        "66": {
            "class_type": "ModelSamplingAuraFlow",
            "inputs": {"model": model, "shift": settings.comfyui_scheduler_shift},
        },
        "68": {"class_type": "CLIPTextEncode", "inputs": {"clip": clip, "text": prompt}},
        "80": {"class_type": "CLIPTextEncode", "inputs": {"clip": clip, "text": negative_prompt}},
        "67": {
            "class_type": "EmptySD3LatentImage",
            "inputs": {
                "width": settings.comfyui_width,
                "height": settings.comfyui_height,
                "batch_size": 1,
            },
        },
        SAMPLER_NODE: {
            "class_type": "KSampler",
            "inputs": {
                "seed": seed,
                "steps": settings.comfyui_inference_steps,
                "cfg": settings.comfyui_guidance_scale,
                "sampler_name": settings.comfyui_sampler,
                "scheduler": settings.comfyui_scheduler,
                "denoise": 1.0,
                "model": ["66", 0],
                "positive": ["68", 0],
                "negative": ["80", 0],
                "latent_image": ["67", 0],
            },
        },
        "65": {
            "class_type": "VAEDecode",
            "inputs": {"samples": [SAMPLER_NODE, 0], "vae": ["70", 0]},
        },
        PREVIEW_NODE: {"class_type": "PreviewImage", "inputs": {"images": ["65", 0]}},
    }
    if lora_name:
        workflow["73"] = {
            "class_type": "LoraLoader",
            "inputs": {
                "model": ["69", 0],
                "clip": ["71", 0],
                "lora_name": lora_name,
                "strength_model": lora_scale,
                "strength_clip": lora_scale,
            },
        }
    return workflow


class ComfyUIAdapter:
    """Uses the backend job queue and a dedicated ComfyUI for GPU inference."""

    def __init__(
        self, settings: Settings, style_profiles: StyleProfileRegistry | None = None
    ) -> None:
        self._settings = settings
        self._url = str(settings.comfyui_url).rstrip("/")
        self._prompt_builder = ZImagePromptBuilder(settings, style_profiles)

    def load(self) -> None:
        """ComfyUI loads models on the first submission and retains them between images."""

    def unload(self) -> None:
        """Wait until ComfyUI has handled its asynchronous VRAM release request."""
        start = monotonic()
        deadline = start + self._settings.comfyui_handoff_timeout_seconds
        while True:
            queue = self._json_request("/queue", deadline)
            running, pending = queue.get("queue_running"), queue.get("queue_pending")
            if not isinstance(running, list) or not isinstance(pending, list):
                raise RuntimeError("ComfyUI devolvió una cola inválida.")
            if not running and not pending:
                break
            sleep(min(0.25, _remaining(deadline)))

        self._json_request("/free", deadline, {"unload_models": True, "free_memory": True})
        # The server sets flags in /free and consumes them between graph executions.
        # The first marker can race with the flag. The second can only finish
        # after the server has processed it, so ACE-Step can safely acquire CUDA.
        marker = {
            "1": {
                "class_type": "EmptyImage",
                "inputs": {"width": 1, "height": 1, "batch_size": 1, "color": 0},
            },
            "2": {"class_type": "PreviewImage", "inputs": {"images": ["1", 0]}},
        }
        for _ in range(2):
            marker_id = self._submit(marker, deadline)
            self._wait_for_history(marker_id, deadline, poll_interval=0.1)

        logger.info("ComfyUI GPU handoff seconds=%.3f", monotonic() - start)

    def generate(self, payload: dict[str, Any], seed: int | None) -> GeneratedMedia:
        started = monotonic()
        profile = self._prompt_builder.resolve_profile(payload)
        prompt = self._prompt_builder.prepare(payload, profile)
        lora_name = None
        if profile.lora_asset_id:
            lora_name = get_lora_asset(self._settings, profile.lora_asset_id).filename
        elif profile.lora_path is not None:
            lora_name = profile.lora_path.name
        effective_seed = seed if seed is not None else secrets.randbelow(4_294_967_296)
        workflow = build_comfyui_workflow(
            self._settings, prompt, effective_seed, lora_name, profile.lora_scale
        )
        submitted = monotonic()
        deadline = submitted + self._settings.comfyui_timeout_seconds
        prompt_id = self._submit(workflow, deadline)
        accepted = monotonic()
        entry = self._wait_for_history(prompt_id, deadline)
        completed = monotonic()
        image_ref = _preview_image_ref(entry)
        content = self._request("/view?" + urlencode(image_ref), deadline)
        downloaded = monotonic()
        buffer = io.BytesIO()
        expected_size = (self._settings.comfyui_width, self._settings.comfyui_height)
        with Image.open(io.BytesIO(content), formats=["PNG"]) as source:
            if source.size != expected_size:
                raise RuntimeError("ComfyUI devolvió una imagen con dimensiones inesperadas.")
            factor = self._settings.comfyui_upscale_factor
            width, height = source.width * factor, source.height * factor
            # ComfyUI can embed the prompt and graph in the temporary PNG.
            source.info.clear()
            image: Image.Image = source
            if factor > 1:
                image = source.resize((width, height), Image.Resampling.LANCZOS)
            image.save(buffer, format="PNG", compress_level=1)

        comfy_queue, comfy_execution, cached_sampler = _execution_stats(entry)
        logger.info(
            "ComfyUI image prompt_id=%s source=%sx%s output=%sx%s prompt_seconds=%.3f "
            "submit_seconds=%.3f wait_seconds=%.3f comfy_queue_seconds=%s "
            "comfy_execution_seconds=%s cached_sampler=%s download_seconds=%.3f "
            "png_seconds=%.3f adapter_seconds=%.3f",
            prompt_id,
            *expected_size,
            width,
            height,
            submitted - started,
            accepted - submitted,
            completed - accepted,
            comfy_queue,
            comfy_execution,
            cached_sampler,
            downloaded - completed,
            monotonic() - downloaded,
            monotonic() - started,
        )
        return GeneratedMedia(
            content=buffer.getvalue(),
            extension=".png",
            media_type="image/png",
            seed=effective_seed,
            width=width,
            height=height,
        )

    def _submit(self, workflow: dict[str, Any], deadline: float) -> str:
        response = self._json_request("/prompt", deadline, {"prompt": workflow})
        try:
            return str(UUID(response["prompt_id"]))
        except (AttributeError, KeyError, TypeError, ValueError):
            raise RuntimeError(
                "ComfyUI no devolvió un identificador de generación válido."
            ) from None

    def _wait_for_history(
        self, prompt_id: str, deadline: float, poll_interval: float = 0.25
    ) -> dict[str, Any]:
        while True:
            history = self._json_request(f"/history/{prompt_id}", deadline)
            if prompt_id in history:
                entry = history[prompt_id]
                status = entry.get("status") if isinstance(entry, dict) else None
                if not isinstance(status, dict) or status.get("status_str") != "success":
                    raise RuntimeError(f"ComfyUI falló durante la ejecución ({prompt_id}).")
                return entry
            sleep(min(poll_interval, _remaining(deadline)))

    def _json_request(
        self, path: str, deadline: float, body: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        raw = self._request(path, deadline, body)
        try:
            data = json.loads(raw) if raw else {}
        except (ValueError, UnicodeError):
            raise RuntimeError("ComfyUI devolvió JSON inválido.") from None
        if not isinstance(data, dict):
            raise RuntimeError("ComfyUI devolvió una respuesta inválida.")
        return data

    def _request(self, path: str, deadline: float, body: dict[str, Any] | None = None) -> bytes:
        request = Request(
            self._url + path,
            data=json.dumps(body).encode("utf-8") if body is not None else None,
            headers={"Content-Type": "application/json"} if body is not None else {},
        )
        while True:
            timeout = min(10.0, _remaining(deadline))
            try:
                with urlopen(request, timeout=timeout) as response:
                    return response.read()
            except HTTPError as error:
                status = error.code
                error.close()
                if path == "/prompt" and status == 400:
                    raise RuntimeError(
                        "ComfyUI rechazó el workflow. Revisa los modelos, nodos y LoRA."
                    ) from None
                if body is not None or status not in {502, 503, 504}:
                    raise RuntimeError(f"ComfyUI respondió con HTTP {status}.") from None
            except (OSError, HTTPException):
                # Retrying POST /prompt could enqueue the same prompt twice.
                if body is not None:
                    raise RuntimeError(
                        "No se pudo comunicar con ComfyUI. Revisa COMFYUI_URL."
                    ) from None
            sleep(min(0.25, _remaining(deadline)))


def _remaining(deadline: float) -> float:
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise TimeoutError("ComfyUI no completó la operación dentro del tiempo configurado.")
    return remaining


def _preview_image_ref(entry: dict[str, Any]) -> dict[str, str]:
    try:
        (image,) = entry["outputs"][PREVIEW_NODE]["images"]
        file = image["filename"]
        subfolder = image["subfolder"]
        if not isinstance(file, str) or not isinstance(subfolder, str) or image["type"] != "temp":
            raise ValueError
        return {"filename": file, "subfolder": subfolder, "type": "temp"}
    except (KeyError, TypeError, ValueError):
        raise RuntimeError("ComfyUI no devolvió el PNG temporal esperado.") from None


def _execution_stats(
    entry: dict[str, Any],
) -> tuple[float | None, float | None, bool | None]:
    """Read optional ComfyUI timings in milliseconds without using our clock."""
    try:
        timings: dict[str, dict[str, Any]] = dict(entry["status"]["messages"])
        queued = entry["prompt"][3]["create_time"]
        started = timings["execution_start"]["timestamp"]
        finished = timings["execution_success"]["timestamp"]
        cached = SAMPLER_NODE in timings.get("execution_cached", {}).get("nodes", [])
        return round((started - queued) / 1000, 3), round((finished - started) / 1000, 3), cached
    except (KeyError, IndexError, AttributeError, TypeError, ValueError):
        return None, None, None

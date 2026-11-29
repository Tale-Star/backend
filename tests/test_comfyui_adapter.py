"""ComfyUI API contract tests without a model process or GPU."""

import io
import json
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request

import pytest
from PIL import Image
from PIL.PngImagePlugin import PngInfo

import app.generative_media.infrastructure.comfyui_adapter as comfyui_module
from app.generative_media.domain.generation_policy import IMAGE_NEGATIVE_PROMPT
from app.generative_media.infrastructure.comfyui_adapter import (
    ComfyUIAdapter,
    build_comfyui_workflow,
)
from app.generative_media.infrastructure.style_profiles import StyleProfileRegistry
from app.shared.config.settings import Settings
from app.shared.errors import AppError

PROMPT_ID = "03c58c1f-167b-492d-b774-232fb2abf41e"


def test_comfyui_workflow_matches_bumbi_settings() -> None:
    settings = Settings(_env_file=None)
    workflow = build_comfyui_workflow(
        settings, "storybook illustration", 0, "zimagebase_flat_color_v2.1.safetensors", 1.0
    )
    assert workflow["69"]["inputs"]["unet_name"] == "z_image_turbo_bf16.safetensors"
    assert workflow["71"]["inputs"] == {
        "clip_name": "qwen_3_4b.safetensors",
        "type": "lumina2",
        "device": "default",
    }
    assert workflow["70"]["inputs"]["vae_name"] == "ae.safetensors"
    assert workflow["73"]["inputs"] == {
        "model": ["69", 0],
        "clip": ["71", 0],
        "lora_name": "zimagebase_flat_color_v2.1.safetensors",
        "strength_model": 1.0,
        "strength_clip": 1.0,
    }
    assert workflow["66"]["inputs"] == {"model": ["73", 0], "shift": 1}
    assert workflow["67"]["inputs"] == {"width": 720, "height": 720, "batch_size": 1}
    assert workflow["64"]["inputs"] == {
        "seed": 0,
        "steps": 12,
        "cfg": 1.0,
        "sampler_name": "euler",
        "scheduler": "simple",
        "denoise": 1.0,
        "model": ["66", 0],
        "positive": ["68", 0],
        "negative": ["80", 0],
        "latent_image": ["67", 0],
    }
    assert workflow["80"]["inputs"]["text"] == IMAGE_NEGATIVE_PROMPT
    assert workflow["9"] == {"class_type": "PreviewImage", "inputs": {"images": ["65", 0]}}


def test_comfyui_workflow_without_lora_uses_unmodified_model() -> None:
    workflow = build_comfyui_workflow(Settings(_env_file=None), "A star", 1, None, 1)
    assert "73" not in workflow
    assert workflow["66"]["inputs"]["model"] == ["69", 0]
    assert workflow["68"]["inputs"]["clip"] == ["71", 0]
    assert workflow["80"]["inputs"]["clip"] == ["71", 0]


def test_comfyui_downloads_one_png_and_preserves_seed_style_and_resize(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    profile_file = tmp_path / "profiles.json"
    profile_file.write_text(
        json.dumps(
            {
                "Flat Color": {
                    "lora_asset": "flat_color_zimage_base",
                    "lora_scale": 0.75,
                    "prompt": "clean, flat shapes",
                }
            }
        ),
        encoding="utf-8",
    )
    settings = Settings(
        _env_file=None,
        comfyui_width=512,
        comfyui_height=512,
        comfyui_inference_steps=8,
        comfyui_upscale_factor=2,
    )
    adapter = ComfyUIAdapter(settings, StyleProfileRegistry(profile_file))
    png = io.BytesIO()
    metadata = PngInfo()
    metadata.add_text("prompt", "private prompt")
    Image.new("RGB", (512, 512), "red").save(png, format="PNG", pnginfo=metadata)
    image_ref = {"filename": "look & find.png", "subfolder": "", "type": "temp"}
    calls: list[str] = []

    def fake_urlopen(request: Request, *, timeout: float) -> io.BytesIO:
        assert timeout > 0
        url = urlsplit(request.full_url)
        calls.append(url.path)
        if url.path == "/prompt":
            assert request.data is not None
            workflow = json.loads(request.data)["prompt"]
            assert workflow["64"]["inputs"]["seed"] == 0
            assert workflow["64"]["inputs"]["steps"] == 8
            assert workflow["73"]["inputs"]["lora_name"] == "zimagebase_flat_color_v2.1.safetensors"
            assert workflow["73"]["inputs"]["strength_model"] == 0.75
            prompt = workflow["68"]["inputs"]["text"]
            assert "Child-appropriate" in prompt
            assert "clean, flat shapes" in prompt
            return io.BytesIO(json.dumps({"prompt_id": PROMPT_ID}).encode())
        if url.path == f"/history/{PROMPT_ID}":
            if calls.count(url.path) == 1:
                raise URLError("temporary timeout")
            entry = {
                "status": {"status_str": "success"},
                "outputs": {"9": {"images": [image_ref]}},
            }
            return io.BytesIO(json.dumps({PROMPT_ID: entry}).encode())
        assert url.path == "/view"
        assert parse_qs(url.query, keep_blank_values=True) == {
            key: [value] for key, value in image_ref.items()
        }
        return io.BytesIO(png.getvalue())

    monkeypatch.setattr(comfyui_module, "urlopen", fake_urlopen)
    monkeypatch.setattr(comfyui_module, "sleep", lambda _interval: None)
    result = adapter.generate({"FreePrompt": "A red apple", "Style": "Flat Color"}, seed=0)

    assert calls == ["/prompt", f"/history/{PROMPT_ID}", f"/history/{PROMPT_ID}", "/view"]
    assert result.seed == 0
    assert result.media_type == "image/png"
    assert result.extension == ".png"
    assert (result.width, result.height) == (1024, 1024)
    with Image.open(io.BytesIO(result.content)) as image:
        assert image.size == (1024, 1024)
        assert image.getpixel((0, 0)) == (255, 0, 0)
        assert "prompt" not in image.info


def test_comfyui_rejects_http_errors_and_never_downloads_failed_history(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    adapter = ComfyUIAdapter(Settings(_env_file=None))

    def fake_urlopen(request: Request, *, timeout: float) -> io.BytesIO:
        if request.full_url.endswith("/prompt"):
            return io.BytesIO(json.dumps({"prompt_id": PROMPT_ID}).encode())
        assert request.full_url.endswith(f"/history/{PROMPT_ID}")
        failed = {PROMPT_ID: {"status": {"status_str": "error", "messages": []}}}
        return io.BytesIO(json.dumps(failed).encode())

    monkeypatch.setattr(comfyui_module, "urlopen", fake_urlopen)
    with pytest.raises(RuntimeError, match="ComfyUI falló durante la ejecución"):
        adapter.generate({"FreePrompt": "A red apple"}, seed=1)

    def unavailable(request: Request, *, timeout: float) -> io.BytesIO:
        raise HTTPError(request.full_url, 400, "bad workflow", {}, None)

    monkeypatch.setattr(comfyui_module, "urlopen", unavailable)
    with pytest.raises(RuntimeError, match="ComfyUI rechazó el workflow"):
        adapter.generate({"FreePrompt": "A red apple"}, seed=1)


def test_comfyui_keeps_request_validation_before_submission(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def unexpected_request(*args: object, **kwargs: object) -> None:
        pytest.fail("Invalid prompt should not be submitted")

    monkeypatch.setattr(comfyui_module, "urlopen", unexpected_request)
    adapter = ComfyUIAdapter(Settings(_env_file=None))
    with pytest.raises(AppError, match="contenido explícito"):
        adapter.generate({"FreePrompt": "blood and gore"}, seed=1)


def test_comfyui_handoff_waits_for_queue_and_runs_two_barriers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    adapter = ComfyUIAdapter(Settings(_env_file=None))
    calls: list[str] = []

    def fake_urlopen(request: Request, *, timeout: float) -> io.BytesIO:
        path = urlsplit(request.full_url).path
        calls.append(path)
        if path == "/queue":
            queue = {"queue_running": [PROMPT_ID] if len(calls) == 1 else [], "queue_pending": []}
            return io.BytesIO(json.dumps(queue).encode())
        if path == "/free":
            assert request.data is not None
            assert json.loads(request.data) == {"unload_models": True, "free_memory": True}
            return io.BytesIO()
        if path == "/prompt":
            assert request.data is not None
            marker = json.loads(request.data)["prompt"]
            assert {node["class_type"] for node in marker.values()} == {
                "EmptyImage",
                "PreviewImage",
            }
            return io.BytesIO(json.dumps({"prompt_id": PROMPT_ID}).encode())
        assert path == f"/history/{PROMPT_ID}"
        entry = {PROMPT_ID: {"status": {"status_str": "success"}}}
        return io.BytesIO(json.dumps(entry).encode())

    monkeypatch.setattr(comfyui_module, "urlopen", fake_urlopen)
    monkeypatch.setattr(comfyui_module, "sleep", lambda _interval: None)
    adapter.unload()
    assert calls == [
        "/queue",
        "/queue",
        "/free",
        "/prompt",
        f"/history/{PROMPT_ID}",
        "/prompt",
        f"/history/{PROMPT_ID}",
    ]

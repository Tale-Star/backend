"""Prompt and style profile preparation shared by the real Z-Image engines."""

from __future__ import annotations

from typing import Any

from app.generative_media.domain.generation_policy import (
    IMAGE_POSITIVE_GUIDANCE,
    validate_image_content,
)
from app.generative_media.infrastructure.prompt_translation import PromptTranslator
from app.generative_media.infrastructure.style_profiles import (
    StyleProfileConfiguration,
    StyleProfileRegistry,
)
from app.shared.config.settings import Settings


class ZImagePromptBuilder:
    """Applies the same style, translation and child-content policies to both engines."""

    def __init__(
        self, settings: Settings, style_profiles: StyleProfileRegistry | None = None
    ) -> None:
        self._style_profiles = style_profiles or StyleProfileRegistry(
            settings.zimage_style_profiles_file
        )
        self._translator = PromptTranslator(settings)

    def prepare(self, payload: dict[str, Any], profile: StyleProfileConfiguration) -> str:
        validate_image_content(payload)
        validate_image_content(profile.prompt_instruction)
        prompt = self._translator.translate_if_spanish(build_zimage_prompt(payload, profile))
        validate_image_content(prompt)
        return f"{IMAGE_POSITIVE_GUIDANCE} {prompt}"

    def resolve_profile(self, payload: dict[str, Any]) -> StyleProfileConfiguration:
        name = _text(payload.get("Style"))
        configured = self._style_profiles.resolve(name)
        details = payload.get("StyleProfileDetails")
        if not isinstance(details, dict):
            return configured
        modifier = details.get("prompt_modifier")
        visual_settings = details.get("visual_settings")
        if not isinstance(visual_settings, dict):
            visual_settings = {}
        asset_id = visual_settings.get("zimage_lora_asset", configured.lora_asset_id)
        if asset_id is not None and not isinstance(asset_id, str):
            raise ValueError("visual_settings.zimage_lora_asset debe ser un identificador de LoRA.")
        scale = visual_settings.get("zimage_lora_scale", configured.lora_scale)
        if not isinstance(scale, int | float) or not 0 <= float(scale) <= 2:
            raise ValueError("visual_settings.zimage_lora_scale debe estar entre 0 y 2.")
        prompt = (
            modifier
            if isinstance(modifier, str) and modifier.strip()
            else configured.prompt_instruction
        )
        return StyleProfileConfiguration(
            prompt_instruction=prompt,
            lora_path=configured.lora_path,
            lora_scale=float(scale),
            lora_asset_id=asset_id,
        )


def build_zimage_prompt(
    payload: dict[str, Any], profile: StyleProfileConfiguration | None = None
) -> str:
    """Convierte el contrato público de imagen en prompt ordenado y reproducible."""
    selected_profile = profile or StyleProfileConfiguration(prompt_instruction="")
    parts = [
        (
            _label(
                "Character appearance",
                _character_descriptions(payload["CharacterDescriptions"]),
            )
            if "CharacterDescriptions" in payload
            else _label("Characters", payload.get("Characters"))
        ),
        _label("Action", payload.get("Action")),
        _label("Emotion", payload.get("Emotion")),
        _label("Scene", payload.get("Scene")),
        _label("Moment", payload.get("Moment")),
        _label("Objects", payload.get("Objects")),
        _label("Additional details", payload.get("Extra")),
        _label("Creative prompt", payload.get("FreePrompt")),
        selected_profile.prompt_instruction.strip(),
    ]
    prompt = ". ".join(part for part in parts if part)
    return prompt or "A colorful storybook illustration."


def _character_descriptions(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [
        item["description"].strip()
        for item in value
        if isinstance(item, dict)
        and isinstance(item.get("description"), str)
        and item["description"].strip()
    ]


def _label(label: str, value: Any) -> str:
    if isinstance(value, list):
        values = [str(item).strip() for item in value if str(item).strip()]
        value_text = ", ".join(values)
    else:
        value_text = _text(value)
    return f"{label}: {value_text}" if value_text else ""


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""

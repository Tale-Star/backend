"""Behavioral regression checks for generation constraints, resizing and terms."""

import io
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PIL import Image

from app.generative_media.application.generation_worker import GenerationWorker
from app.generative_media.domain.generation_job import (
    GenerationJob,
    GenerationStatus,
    GenerationType,
)
from app.generative_media.domain.generation_policy import (
    IMAGE_NEGATIVE_PROMPT,
    validate_image_content,
    validate_music_duration,
)
from app.generative_media.infrastructure.acestep_adapter import AceStepAdapter
from app.generative_media.infrastructure.zimage_adapter import ZImageAdapter
from app.shared.config.settings import Settings
from app.shared.errors import AppError


@pytest.mark.parametrize("duration", [29, 211, 600, 10, True, 30.5, None])
def test_duration_policy_rejects_out_of_range_values(duration):
    with pytest.raises(AppError, match="30 y 210"):
        validate_music_duration({"Duration": duration})


@pytest.mark.parametrize("duration, expected", [(29, 422), (30, 202), (210, 202), (211, 422)])
@pytest.mark.parametrize("output", ["song", "instrumental"])
def test_api_duration_boundaries(api_client, auth_headers, duration, expected, output):
    result = api_client.post(
        "/api/v1/generations/music",
        headers=auth_headers,
        json={
            "Duration": duration,
            "Bpm": 90,
            "Language": "English",
            "Output": output,
            "Sections": [{"Type": "Chorus", "Text": "A friendly song"}],
        },
    )
    assert result.status_code == expected, result.text


def test_legacy_music_job_is_rejected_before_runtime_load():
    job = GenerationJob(type=GenerationType.MUSIC, payload={"Duration": 600})
    job.mark_processing()
    jobs = Mock()
    jobs.claim_next.return_value = job
    runtime = Mock()
    music = Mock()
    worker = GenerationWorker(jobs, Mock(), music, Mock(), runtime=runtime)
    assert worker.run_once() == job.id
    assert job.status is GenerationStatus.FAILED
    runtime.activate.assert_not_called()
    music.generate.assert_not_called()
    jobs.save.assert_called_once_with(job)


def test_direct_music_adapter_rejects_invalid_duration_before_loading():
    adapter = AceStepAdapter(Settings(_env_file=None))
    adapter.load = Mock()
    with pytest.raises(AppError):
        adapter.generate({"Duration": 211}, None)
    adapter.load.assert_not_called()


@pytest.mark.parametrize("text", ["graphic blood", "una escena con sangre", "PORNOGRAFÍA"])
def test_image_api_rejects_explicit_content(api_client, auth_headers, text):
    response = api_client.post(
        "/api/v1/generations/images", headers=auth_headers, json={"FreePrompt": text}
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "inappropriate_image_request"


def test_image_policy_checks_nested_character_descriptions_without_substring_matches():
    with pytest.raises(AppError):
        validate_image_content({"CharacterDescriptions": [{"description": "a corpse"}]})
    validate_image_content({"FreePrompt": "A cheerful bloodhound playing in the garden"})


@pytest.mark.parametrize("factor", [1, 2])
def test_image_upscale_and_seed_behavior(monkeypatch, factor):
    adapter = ZImageAdapter(Settings(_env_file=None, zimage_upscale_factor=factor))
    source = Image.new("RGB", (512, 512), color=(40, 100, 200))
    pipeline = Mock(return_value=SimpleNamespace(images=[source]))
    generator = Mock()
    generator.manual_seed.return_value = generator
    adapter._pipeline = pipeline
    adapter._torch = SimpleNamespace(Generator=Mock(return_value=generator))
    adapter._device = "cpu"
    monkeypatch.setattr(
        "app.generative_media.infrastructure.zimage_adapter.secrets.randbelow",
        Mock(side_effect=[123, 456]),
    )
    results = [
        adapter.generate({"FreePrompt": "A friendly star"}, seed) for seed in [None, None, 0]
    ]
    assert [result.seed for result in results] == [123, 456, 0]
    args = pipeline.call_args.kwargs
    assert (args["width"], args["height"], args["num_inference_steps"]) == (512, 512, 8)
    assert args["negative_prompt"] == IMAGE_NEGATIVE_PROMPT
    assert args["num_images_per_prompt"] == 1
    for result in results:
        assert (result.width, result.height) == (512 * factor, 512 * factor)
        with Image.open(io.BytesIO(result.content)) as saved:
            assert saved.size == (result.width, result.height)
            assert saved.getpixel((0, 0)) == (40, 100, 200)


def test_terms_public_version_and_openapi_link(api_client):
    response = api_client.get("/api/v1/legal/terms")
    assert response.status_code == 200
    assert response.json()["version"] == "1.1"
    content = " ".join(section["content"] for section in response.json()["sections"])
    assert "escuchar el audio completo" in content
    assert "derechos irrenunciables" in content
    assert api_client.get("/openapi.json").json()["info"]["termsOfService"] == "/api/v1/legal/terms"

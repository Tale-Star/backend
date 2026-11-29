"""Demo lifecycle, ownership, import rollback and real audio metadata checks."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from uuid import UUID

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.content_library.infrastructure.models import LibraryItemRecord
from app.creative_authoring.infrastructure.models import StoryRecord
from app.generative_media.application.generation_worker import GenerationWorker
from app.generative_media.infrastructure.fixture_generators import (
    FixtureCatalog,
    FixtureImageGenerator,
    FixtureMusicGenerator,
)
from app.generative_media.infrastructure.generation_job_repository import (
    SqlAlchemyGenerationJobRepository,
)
from app.generative_media.infrastructure.local_asset_storage import LocalAssetStorage
from app.shared.config.settings import Settings
from worker.seed_demo import seed_demo

ROOT = Path(__file__).resolve().parents[1]


def configured(settings: Settings) -> Settings:
    return settings.model_copy(
        update={
            "demo_fixtures_directory": ROOT / "fixtures",
            "demo_generation_delay_seconds": 0,
            "zimage_style_profiles_file": ROOT / "config/zimage-style-profiles.json",
        }
    )


def test_fixture_job_has_a_new_owned_asset_and_png(
    api_app: FastAPI,
    api_client: TestClient,
    auth_headers: dict[str, str],
    test_settings: Settings,
) -> None:
    settings = configured(test_settings)
    ids = []
    with api_app.state.session_factory() as session:
        processor = GenerationWorker(
            SqlAlchemyGenerationJobRepository(session),
            FixtureImageGenerator(settings),
            FixtureMusicGenerator(settings),
            LocalAssetStorage(settings.media_directory),
        )
        for _ in range(2):
            created = api_client.post(
                "/api/v1/generations/images",
                headers=auth_headers,
                json={"FreePrompt": "Un conejo en el jardín", "Seed": 0},
            )
            assert created.status_code == 202
            job_id = created.json()["id"]
            assert processor.run_once() == UUID(job_id)
            result = api_client.get(f"/api/v1/generations/{job_id}", headers=auth_headers).json()
            assert result["status"] == "Succeeded"
            asset = result["result"]["asset_id"]
            response = api_client.get(f"/api/v1/media/assets/{asset}", headers=auth_headers)
            assert response.status_code == 200
            assert response.content.startswith(b"\x89PNG\r\n\x1a\n")
            ids.append(asset)
    assert ids[0] != ids[1]
    other = api_client.post(
        "/api/v1/auth/register",
        json={
            "email": "other@example.com",
            "display_name": "Other",
            "password": "test-password-456",
        },
    ).json()
    headers = {"Authorization": "Bearer " + other["access_token"]}
    assert api_client.get(f"/api/v1/media/assets/{ids[0]}", headers=headers).status_code == 404
    assert api_client.get(f"/api/v1/media/assets/{ids[0]}").status_code == 401


def test_import_is_owned_idempotent_and_preserves_edits_and_deletions(
    api_app: FastAPI,
    api_client: TestClient,
    auth_headers: dict[str, str],
    test_settings: Settings,
) -> None:
    settings = configured(test_settings)
    owner = UUID(api_client.get("/api/v1/auth/me", headers=auth_headers).json()["id"])
    api_client.post(
        "/api/v1/characters",
        headers=auth_headers,
        json={"name": "Luna", "visual_description": "Existing Luna"},
    )
    with api_app.state.session_factory() as session:
        assert seed_demo(session, settings, owner)
        story = session.scalar(select(StoryRecord).where(StoryRecord.owner_id == owner))
        assert story is not None
        story.title = "My edited title"
        removed = session.scalar(
            select(LibraryItemRecord).where(LibraryItemRecord.owner_id == owner)
        )
        session.delete(removed)
        session.commit()
        assert not seed_demo(session, settings, owner)
        assert session.get(StoryRecord, story.id).title == "My edited title"
    library = api_client.get("/api/v1/library", headers=auth_headers).json()
    assert len(library) == len(FixtureCatalog(settings.demo_fixtures_directory).data["images"]) + 7
    stories = api_client.get("/api/v1/stories", headers=auth_headers).json()
    assert len(stories) == 4
    for story in stories:
        pages = api_client.get(f"/api/v1/stories/{story['id']}/pages", headers=auth_headers).json()
        assert len(pages) == 4
        for page in pages:
            asset = page["visual_config"]["asset_id"]
            assert (
                api_client.get(f"/api/v1/media/assets/{asset}", headers=auth_headers).status_code
                == 200
            )
    characters = api_client.get("/api/v1/characters", headers=auth_headers).json()
    assert len(characters) == 3
    assert (
        next(x for x in characters if x["name"] == "Luna")["visual_description"] == "Existing Luna"
    )


def test_seed_failure_rolls_back_rows_and_owned_files(
    api_app: FastAPI,
    api_client: TestClient,
    auth_headers: dict[str, str],
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = configured(test_settings)
    owner = UUID(api_client.get("/api/v1/auth/me", headers=auth_headers).json()["id"])
    with api_app.state.session_factory() as session:
        original = session.commit
        monkeypatch.setattr(session, "commit", lambda: (_ for _ in ()).throw(OSError("disk full")))
        with pytest.raises(OSError, match="disk full"):
            seed_demo(session, settings, owner)
        assert not list((settings.media_directory / owner.hex).rglob("*.png"))
        assert not list((settings.media_directory / owner.hex).rglob("*.flac"))
        monkeypatch.setattr(session, "commit", original)
        assert seed_demo(session, settings, owner)


def test_catalog_checksums_reject_modified_fixture(tmp_path: Path) -> None:
    shutil.copytree(ROOT / "fixtures", tmp_path / "catalog")
    metadata = json.loads((tmp_path / "catalog/catalog.json").read_text("utf-8"))
    target = tmp_path / "catalog" / metadata["images"][0]["file"]
    target.write_bytes(b"corrupted")
    with pytest.raises(ValueError, match="checksum"):
        FixtureCatalog(tmp_path / "catalog")


@pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="FFmpeg integration runs in the CPU deployment image",
)
def test_fixture_audio_duration_and_bpm_describe_actual_file(
    test_settings: Settings, tmp_path: Path
) -> None:
    settings = configured(test_settings)
    output = FixtureMusicGenerator(settings).generate(
        {"Duration": 61, "Bpm": 180, "Language": "English", "Output": "song"}, 42
    )
    target = tmp_path / "song.flac"
    target.write_bytes(output.content)
    metadata = json.loads(
        subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", str(target)]
        )
    )
    assert float(metadata["format"]["duration"]) == pytest.approx(61, abs=0.002)
    assert output.duration == 61
    assert output.bpm in (100, 160)
    assert output.language == "Español"
    assert not any("prompt" in key.lower() for key in metadata["format"].get("tags", {}))

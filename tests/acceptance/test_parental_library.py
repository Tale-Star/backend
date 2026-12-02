"""Acceptance tests for parental controls and saving illustrations through the API."""

from pathlib import Path
from uuid import UUID

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx import Response
from pydantic import SecretStr
from pytest_bdd import given, parsers, scenarios, then, when

from app.generative_media.application.generation_worker import GenerationWorker
from app.generative_media.infrastructure.fixture_generators import (
    FixtureImageGenerator,
    FixtureMusicGenerator,
)
from app.generative_media.infrastructure.generation_job_repository import (
    SqlAlchemyGenerationJobRepository,
)
from app.shared.config.settings import Settings

scenarios("parental_library.feature")


@pytest.fixture
def test_settings(test_settings: Settings, tmp_path: Path) -> Settings:
    """Use the shared temporary schema and paths with catalog fixture adapters."""
    return test_settings.model_copy(
        update={
            "jwt_secret_key": SecretStr("acceptance-tests-local-signing-key-only"),
            "image_generator": "fixture",
            "music_generator": "fixture",
            "demo_fixtures_directory": Path(__file__).resolve().parents[2] / "fixtures",
            "demo_generation_delay_seconds": 0,
            "model_cache_directory": tmp_path / "model-cache",
            "model_downloads_enabled": False,
        }
    )


@given(
    parsers.parse('a parent is signed in to an account with parental PIN "{pin}"'),
    target_fixture="parent_headers",
)
def sign_in_with_parental_pin(api_client: TestClient, pin: str) -> dict[str, str]:
    credentials = {"email": "parent@example.com", "password": "acceptance-example-password"}
    registered = api_client.post(
        "/api/v1/auth/register",
        json={**credentials, "display_name": "Parent account", "parental_pin": pin},
    )
    assert registered.status_code == 201, registered.text
    assert registered.json()["user"]["pin_configured"] is True

    login = api_client.post("/api/v1/auth/login", json=credentials)
    assert login.status_code == 200, login.text
    assert login.json()["user"]["id"] == registered.json()["user"]["id"]
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


@when(parsers.parse('the parent enters parental PIN "{pin}"'), target_fixture="pin_validation")
def validate_pin(api_client: TestClient, parent_headers: dict[str, str], pin: str) -> Response:
    return api_client.post(
        "/api/v1/auth/parental-pin/validate", headers=parent_headers, json={"pin": pin}
    )


@then(parsers.parse("the API reports that the PIN is {result}"))
def check_pin_validation(pin_validation: Response, result: str) -> None:
    expected = {"valid": True, "invalid": False}[result]
    assert pin_validation.status_code == 200, pin_validation.text
    assert pin_validation.json()["valid"] is expected


@when("the parent requests an illustration of a rabbit in the garden", target_fixture="job_id")
def request_image(api_client: TestClient, parent_headers: dict[str, str]) -> str:
    response = api_client.post(
        "/api/v1/generations/images",
        headers=parent_headers,
        json={"FreePrompt": "A rabbit in the garden", "Seed": 0},
    )
    assert response.status_code == 202, response.text
    assert response.json()["status"] == "Pending"
    return response.json()["id"]


@when("the illustration request is processed", target_fixture="asset_id")
def process_image(
    api_app: FastAPI,
    api_client: TestClient,
    test_settings: Settings,
    parent_headers: dict[str, str],
    job_id: str,
) -> str:
    with api_app.state.session_factory() as session:
        worker = GenerationWorker(
            SqlAlchemyGenerationJobRepository(session),
            FixtureImageGenerator(test_settings),
            FixtureMusicGenerator(test_settings),
            api_app.state.asset_storage,
        )
        assert worker.run_once() == UUID(job_id)

    response = api_client.get(f"/api/v1/generations/{job_id}", headers=parent_headers)
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "Succeeded", response.text
    return response.json()["result"]["asset_id"]


@when("the parent saves the illustration as a favorite", target_fixture="library_item_id")
def save_favorite(api_client: TestClient, parent_headers: dict[str, str], asset_id: str) -> str:
    created = api_client.post(
        "/api/v1/library",
        headers=parent_headers,
        json={"type": "image", "resource_id": asset_id, "name": "Rabbit in the garden"},
    )
    assert created.status_code == 201, created.text
    item_id = created.json()["id"]
    favorite = api_client.patch(
        f"/api/v1/library/{item_id}", headers=parent_headers, json={"favorite": True}
    )
    assert favorite.status_code == 200, favorite.text
    return item_id


@then("the illustration appears among the parent's favorites")
def find_favorite(
    api_client: TestClient,
    parent_headers: dict[str, str],
    asset_id: str,
    library_item_id: str,
) -> None:
    response = api_client.get(
        "/api/v1/library",
        headers=parent_headers,
        params={"type": "image", "favorite": "true"},
    )
    assert response.status_code == 200, response.text
    (item,) = response.json()
    assert item["id"] == library_item_id
    assert item["resource_id"] == asset_id
    assert item["name"] == "Rabbit in the garden"
    assert item["favorite"] is True
    assert item["resource_url"] == f"/api/v1/media/assets/{asset_id}"


@then("the parent can open the saved illustration")
def open_saved_image(api_client: TestClient, parent_headers: dict[str, str], asset_id: str) -> None:
    media = api_client.get(f"/api/v1/media/assets/{asset_id}", headers=parent_headers)
    assert media.status_code == 200
    assert media.headers["content-type"] == "image/png"
    assert media.content.startswith(b"\x89PNG\r\n\x1a\n")


@then("another account cannot view the library item or open the illustration")
def library_is_private(
    api_client: TestClient, auth_headers: dict[str, str], asset_id: str, library_item_id: str
) -> None:
    other_library = api_client.get("/api/v1/library", headers=auth_headers)
    assert other_library.status_code == 200, other_library.text
    assert other_library.json() == []
    assert (
        api_client.get(f"/api/v1/library/{library_item_id}", headers=auth_headers).status_code
        == 404
    )
    assert (
        api_client.get(f"/api/v1/media/assets/{asset_id}", headers=auth_headers).status_code == 404
    )

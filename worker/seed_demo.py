"""Import public demo templates once into an existing real account."""

from __future__ import annotations

import argparse
import io
import json
import os
import tempfile
from datetime import UTC, datetime
from uuid import UUID, uuid5

from filelock import FileLock
from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.content_library.infrastructure.models import LibraryItemRecord
from app.creative_authoring.infrastructure.models import (
    CharacterRecord,
    ScenarioRecord,
    StoryPageCharacterRecord,
    StoryPageRecord,
    StoryRecord,
    StyleProfileRecord,
)
from app.generative_media.infrastructure.fixture_generators import FixtureCatalog
from app.generative_media.infrastructure.generation_job_model import GenerationJobRecord
from app.generative_media.infrastructure.local_asset_storage import LocalAssetStorage
from app.identity_access.infrastructure.user_model import UserRecord
from app.shared.config.settings import Settings, get_settings
from app.shared.database.model_registry import register_models
from app.shared.database.session import create_database_engine, create_session_factory


def _store_fixture(
    storage: LocalAssetStorage, owner: UUID, asset: UUID, extension: str, content: bytes
) -> tuple[str, bool]:
    key = f"{owner.hex}/{asset.hex[:2]}/{asset.hex}{extension}"
    target = storage.root / key
    target.parent.mkdir(parents=True, exist_ok=True)
    owner_root = storage.root / owner.hex
    if owner_root.resolve() != owner_root or not target.parent.resolve().is_relative_to(owner_root):
        raise ValueError("Demo asset must remain inside its owner's directory.")
    descriptor, temporary_name = tempfile.mkstemp(prefix=".demo-", dir=target.parent)
    temporary = target.parent / temporary_name
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(temporary, target)
            return key, True
        except FileExistsError:
            with storage.open(asset, extension, owner) as existing:
                if existing.read() != content:
                    raise ValueError("Existing demo asset differs from the catalog.") from None
            return key, False
    finally:
        temporary.unlink(missing_ok=True)


def seed_demo(session: Session, settings: Settings, owner: UUID) -> bool:
    """Atomically seed DB rows, serialize retries, and preserve later edits/deletions."""
    catalog = FixtureCatalog(settings.demo_fixtures_directory)
    storage = LocalAssetStorage(settings.media_directory)
    storage.root.mkdir(parents=True, exist_ok=True)

    def identity(key: str) -> UUID:
        return uuid5(owner, "talestar-demo-v1:" + key)

    marker = identity("catalog:v1")
    with FileLock(str(storage.root / f".demo-seed-{owner.hex}.lock"), timeout=60):
        if session.get(GenerationJobRecord, marker) is not None:
            return False
        if session.get(UserRecord, owner) is None:
            raise ValueError("Register the account before importing demo content.")
        now = datetime.now(UTC)
        timestamps = {"created_at": now, "updated_at": now}
        created_files: list[tuple[UUID, str]] = []
        try:
            characters = []
            existing_characters = {
                x.name.casefold(): x.id
                for x in session.scalars(
                    select(CharacterRecord).where(CharacterRecord.owner_id == owner)
                )
            }
            for name, description in (
                ("Luna", "Una niña pequeña de pelo oscuro y vestido amarillo."),
                ("Nico", "Un conejito blanco de orejas largas."),
                ("Pipo", "Un pajarito azul, pequeño y alegre."),
            ):
                key = existing_characters.get(name.casefold(), identity("character:" + name))
                characters.append(key)
                if name.casefold() in existing_characters:
                    continue
                session.add(
                    CharacterRecord(
                        id=key,
                        owner_id=owner,
                        name=name,
                        description=description,
                        visual_description=description,
                        attributes={},
                        **timestamps,
                    )
                )
            scenarios = []
            existing_scenarios = {
                x.name.casefold(): x.id
                for x in session.scalars(
                    select(ScenarioRecord).where(ScenarioRecord.owner_id == owner)
                )
            }
            for name in (
                "El bosque de los amigos",
                "La colina de las estrellas",
                "El jardín soleado",
            ):
                key = existing_scenarios.get(name.casefold(), identity("scenario:" + name))
                scenarios.append(key)
                if name.casefold() in existing_scenarios:
                    continue
                session.add(
                    ScenarioRecord(
                        id=key,
                        owner_id=owner,
                        name=name,
                        description=name,
                        visual_description=name,
                        seed=None,
                        **timestamps,
                    )
                )
            style_file = settings.zimage_style_profiles_file
            if style_file is None:
                raise ValueError("ZIMAGE_STYLE_PROFILES_FILE is required for demo import.")
            styles = json.loads(style_file.read_text("utf-8"))
            style_ids = {
                x.name.casefold(): x.id
                for x in session.scalars(
                    select(StyleProfileRecord).where(StyleProfileRecord.owner_id == owner)
                )
            }
            for name, config in styles.items():
                if name.casefold() in style_ids:
                    continue
                style_ids[name.casefold()] = identity("style:" + name)
                session.add(
                    StyleProfileRecord(
                        id=style_ids[name.casefold()],
                        owner_id=owner,
                        name=name,
                        description="Estilo de ilustración infantil",
                        prompt_modifier=config["prompt"],
                        visual_settings={
                            "zimage_lora_asset": config["lora_asset"],
                            "zimage_lora_scale": config["lora_scale"],
                        },
                        **timestamps,
                    )
                )
            session.flush()
            assets: dict[str, UUID] = {}
            for kind in ("images", "music"):
                for index, item in enumerate(catalog.data[kind]):
                    asset_id = identity("asset:" + item["file"])
                    content = catalog.read(item)
                    extension = ".png" if kind == "images" else ".flac"
                    media_type = "image/png" if kind == "images" else "audio/flac"
                    asset_path, created = _store_fixture(
                        storage, owner, asset_id, extension, content
                    )
                    if created:
                        created_files.append((asset_id, extension))
                    result = {
                        "asset_id": str(asset_id),
                        "path": asset_path,
                        "asset_path": asset_path,
                        "extension": extension,
                        "media_type": media_type,
                        "seed": index,
                    }
                    if kind == "images":
                        with Image.open(io.BytesIO(content)) as im:
                            result.update(width=im.width, height=im.height)
                    else:
                        result.update(
                            duration=item["duration"], language=item["language"], bpm=item["bpm"]
                        )
                    job_id = (
                        marker
                        if kind == "images" and index == 0
                        else identity("job:" + item["file"])
                    )
                    session.add(
                        GenerationJobRecord(
                            id=job_id,
                            owner_id=owner,
                            type="Image" if kind == "images" else "Music",
                            status="Succeeded",
                            payload={"demo_catalog_version": 1, "fixture": item["file"]},
                            result=result,
                            error_message=None,
                            seed=index,
                            created_at=now,
                            started_at=now,
                            completed_at=now,
                            attempts=1,
                        )
                    )
                    session.add(
                        LibraryItemRecord(
                            id=identity("library:" + item["file"]),
                            owner_id=owner,
                            item_type="image" if kind == "images" else "music",
                            resource_id=asset_id,
                            name=item["title"],
                            description="Creación de muestra de Tale Star.",
                            resource_path=asset_path,
                            media_type=media_type,
                            favorite=index == 0,
                            **timestamps,
                        )
                    )
                    assets[item["file"]] = asset_id
            for index, story in enumerate(catalog.data["stories"]):
                story_id = identity("story:" + story["title"])
                session.add(
                    StoryRecord(
                        id=story_id,
                        owner_id=owner,
                        title=story["title"],
                        description=story["description"],
                        scenario_id=scenarios[index % len(scenarios)],
                        style_profile_id=style_ids["flat color"],
                        seed=index,
                        **timestamps,
                    )
                )
                session.flush()
                for page_number, page in enumerate(story["pages"], 1):
                    page_id = identity(f"page:{index}:{page_number}")
                    session.add(
                        StoryPageRecord(
                            id=page_id,
                            story_id=story_id,
                            page_number=page_number,
                            action=page["text"],
                            text=page["text"],
                            visual_config={"asset_id": str(assets[page["image"]])},
                            seed=page_number,
                            **timestamps,
                        )
                    )
                    session.flush()
                    for position, character_id in enumerate(characters):
                        session.add(
                            StoryPageCharacterRecord(
                                page_id=page_id, character_id=character_id, position=position
                            )
                        )
                session.add(
                    LibraryItemRecord(
                        id=identity("library:story:" + story["title"]),
                        owner_id=owner,
                        item_type="story",
                        resource_id=story_id,
                        name=story["title"],
                        description=story["description"],
                        resource_path=None,
                        media_type=None,
                        favorite=True,
                        **timestamps,
                    )
                )
            session.commit()
            return True
        except Exception:
            session.rollback()
            for asset_id, extension in created_files:
                storage.delete(asset_id, extension, owner)
            raise


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--email", required=True, help="Existing account email; no password is read."
    )
    args = parser.parse_args()
    register_models()
    settings = get_settings()
    engine = create_database_engine(settings)
    try:
        with create_session_factory(engine)() as session:
            user = session.scalar(
                select(UserRecord).where(UserRecord.email == args.email.strip().casefold())
            )
            if user is None:
                raise SystemExit("Register this account in the web/mobile app first.")
            changed = seed_demo(session, settings, user.id)
            print(
                "Demo library imported."
                if changed
                else "Demo library was already imported; no changes."
            )
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()

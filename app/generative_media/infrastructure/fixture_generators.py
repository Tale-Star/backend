"""CPU-only replay of pre-generated media for the deploy demonstration."""

from __future__ import annotations

import hashlib
import io
import json
import secrets
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from time import sleep
from typing import Any

from PIL import Image

from app.generative_media.application.generation_ports import GeneratedMedia
from app.generative_media.domain.generation_policy import (
    validate_image_content,
    validate_music_duration,
)
from app.shared.config.settings import Settings


class FixtureCatalog:
    """Load the immutable demo catalog without account IDs, secrets or model weights."""

    def __init__(self, root: Path) -> None:
        self.root = root.resolve(strict=True)
        self.data: dict[str, Any] = json.loads((self.root / "catalog.json").read_text("utf-8"))
        for kind in ("images", "music"):
            if not self.data.get(kind):
                raise ValueError(f"Demo catalog has no {kind}.")
            for item in self.data[kind]:
                if hashlib.sha256(self.read(item)).hexdigest() != item["sha256"]:
                    raise ValueError(f"Demo fixture checksum mismatch: {item['file']}")

    def read(self, item: dict[str, Any]) -> bytes:
        path = (self.root / item["file"]).resolve(strict=True)
        if not path.is_relative_to(self.root):
            raise ValueError("Fixture path must stay inside the catalog.")
        return path.read_bytes()

    def choose(self, kind: str, payload: dict[str, Any], seed: int) -> dict[str, Any]:
        key = json.dumps([payload, seed], sort_keys=True, ensure_ascii=False).encode()
        index = int.from_bytes(hashlib.sha256(key).digest()[:8], "big")
        choices = self.data[kind]
        return choices[index % len(choices)]


class FixtureImageGenerator:
    def __init__(self, settings: Settings) -> None:
        self.catalog = FixtureCatalog(settings.demo_fixtures_directory)
        self._delay = settings.demo_generation_delay_seconds

    def load(self) -> None:
        pass

    def unload(self) -> None:
        pass

    def generate(self, payload: dict[str, Any], seed: int | None) -> GeneratedMedia:
        validate_image_content(payload)
        actual_seed = seed if seed is not None else secrets.randbelow(2**32)
        item = self.catalog.choose("images", payload, actual_seed)
        content = self.catalog.read(item)
        with Image.open(io.BytesIO(content), formats=["PNG"]) as image:
            width, height = image.size
        sleep(self._delay)
        return GeneratedMedia(content, ".png", "image/png", actual_seed, width, height)


class FixtureMusicGenerator:
    def __init__(self, settings: Settings) -> None:
        self.catalog = FixtureCatalog(settings.demo_fixtures_directory)
        self._delay = settings.demo_generation_delay_seconds

    def load(self) -> None:
        pass

    def unload(self) -> None:
        pass

    def generate(self, payload: dict[str, Any], seed: int | None) -> GeneratedMedia:
        validate_music_duration(payload)
        actual_seed = seed if seed is not None else secrets.randbelow(2**32)
        item = self.catalog.choose("music", payload, actual_seed)
        duration = payload["Duration"]
        content = self.catalog.read(item)
        if abs(item["duration"] - duration) > 0.001:
            # A seekable file lets FLAC write the actual sample count for mobile players.
            with TemporaryDirectory(prefix="talestar-demo-audio-") as directory:
                target = Path(directory) / "song.flac"
                subprocess.run(
                    [
                        "ffmpeg",
                        "-hide_banner",
                        "-loglevel",
                        "error",
                        "-stream_loop",
                        "-1",
                        "-i",
                        str(self.catalog.root / item["file"]),
                        "-t",
                        str(duration),
                        "-map_metadata",
                        "-1",
                        "-vn",
                        "-c:a",
                        "flac",
                        str(target),
                    ],
                    check=True,
                    capture_output=True,
                    timeout=120,
                )
                content = target.read_bytes()
        sleep(self._delay)
        return GeneratedMedia(
            content,
            ".flac",
            "audio/flac",
            actual_seed,
            duration=float(duration),
            bpm=item.get("bpm"),
            language=item.get("language"),
        )

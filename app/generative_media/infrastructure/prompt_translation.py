"""CPU-only Spanish-to-English prompt translation for image generation."""

from __future__ import annotations

import logging
import re
from importlib import import_module
from time import perf_counter
from typing import Any

import langid  # type: ignore[import-untyped]

from app.shared.config.settings import Settings

logger = logging.getLogger(__name__)

SPANISH_MARKERS = frozenset(
    {
        "al",
        "como",
        "con",
        "del",
        "desde",
        "donde",
        "el",
        "ella",
        "ellos",
        "en",
        "es",
        "esta",
        "este",
        "hay",
        "hola",
        "la",
        "las",
        "lo",
        "los",
        "para",
        "pero",
        "por",
        "que",
        "se",
        "sin",
        "son",
        "su",
        "una",
        "uno",
        "unos",
        "unas",
        "y",
    }
)


class PromptTranslator:
    """Lazily loads the MarianMT translator only when a Spanish prompt is received."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._tokenizer: Any | None = None
        self._model: Any | None = None
        self._torch: Any | None = None

    def translate_if_spanish(self, text: str) -> str:
        started = perf_counter()
        if not text.strip() or not _is_spanish(text):
            return text
        detection_seconds = perf_counter() - started
        if self._torch is None:
            logger.info("Loading PyTorch for Marian CPU translation")
            import_started = perf_counter()
            self._torch = import_module("torch")
            logger.info("Marian PyTorch import_seconds=%.3f", perf_counter() - import_started)
        torch = self._torch
        original_threads = torch.get_num_threads()
        translation_threads = min(original_threads, self._settings.prompt_translation_cpu_threads)
        if translation_threads < original_threads:
            torch.set_num_threads(translation_threads)

        cold = self._model is None
        load_started = perf_counter()
        try:
            self._load()
            if self._model is None or self._tokenizer is None:
                raise RuntimeError("El traductor Marian no está inicializado.")

            chunks = _chunks(text)
            translations: list[str] = []
            inference_started = perf_counter()
            logger.info(
                "Marian CPU inference started threads=%s chunks=%s cold=%s",
                translation_threads,
                len(chunks),
                cold,
            )
            with torch.inference_mode():
                for chunk in chunks:
                    encoded = self._tokenizer(
                        chunk,
                        return_tensors="pt",
                        truncation=True,
                        max_length=512,
                    )
                    generated = self._model.generate(**encoded, max_new_tokens=512, num_beams=1)
                    translations.append(
                        self._tokenizer.decode(generated[0], skip_special_tokens=True)
                    )
            inference_seconds = perf_counter() - inference_started
        finally:
            if translation_threads < original_threads:
                torch.set_num_threads(original_threads)

        logger.info(
            "Marian CPU translation cold=%s threads=%s original_threads=%s "
            "detection_seconds=%.3f load_seconds=%.3f inference_seconds=%.3f total_seconds=%.3f",
            cold,
            translation_threads,
            original_threads,
            detection_seconds,
            inference_started - load_started,
            inference_seconds,
            perf_counter() - started,
        )
        return " ".join(part.strip() for part in translations if part.strip())

    def _load(self) -> None:
        if self._model is not None:
            return
        logger.info("Loading Transformers for Marian CPU translation")
        import_started = perf_counter()
        transformers = import_module("transformers")
        logger.info("Marian Transformers import_seconds=%.3f", perf_counter() - import_started)
        cache_directory = self._settings.model_cache_directory.expanduser().resolve()
        cache_directory.mkdir(parents=True, exist_ok=True)
        local_files_only = not self._settings.model_downloads_enabled
        logger.info("Loading Marian tokenizer local_only=%s", local_files_only)
        tokenizer_started = perf_counter()
        tokenizer = transformers.AutoTokenizer.from_pretrained(
            self._settings.prompt_translation_model,
            cache_dir=str(cache_directory),
            local_files_only=local_files_only,
        )
        logger.info("Marian tokenizer load_seconds=%.3f", perf_counter() - tokenizer_started)
        logger.info("Loading Marian weights on CPU")
        weights_started = perf_counter()
        model = transformers.AutoModelForSeq2SeqLM.from_pretrained(
            self._settings.prompt_translation_model,
            cache_dir=str(cache_directory),
            local_files_only=local_files_only,
        ).to("cpu")
        model.eval()
        logger.info("Marian weights load_seconds=%.3f", perf_counter() - weights_started)
        self._tokenizer = tokenizer
        self._model = model


def _chunks(text: str, limit: int = 850) -> list[str]:
    sentences = re.split(r"(?<=[.!?])\s+", text.strip())
    chunks: list[str] = []
    current = ""
    for sentence in sentences:
        if not sentence:
            continue
        while len(sentence) > limit:
            if current:
                chunks.append(current)
                current = ""
            chunks.append(sentence[:limit])
            sentence = sentence[limit:]
        candidate = f"{current} {sentence}".strip()
        if len(candidate) > limit and current:
            chunks.append(current)
            current = sentence
        else:
            current = candidate
    if current:
        chunks.append(current)
    return chunks


def _is_spanish(text: str) -> bool:
    if any(character in text.casefold() for character in "áéíóúüñ¿¡"):
        return True
    words = set(re.findall(r"\b[\w]+\b", text.casefold()))
    if words.intersection(SPANISH_MARKERS):
        return True
    return langid.classify(text)[0] == "es"

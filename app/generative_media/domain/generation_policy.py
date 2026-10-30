"""Shared request policies, including jobs already queued before an API update."""

import re
import unicodedata
from typing import Any

from app.shared.errors import AppError

MIN_MUSIC_SECONDS = 30
MAX_MUSIC_SECONDS = 210

# English conditioning. Turbo with guidance_scale=0 ignores negative conditioning;
# this text is not an image classifier or a guarantee that a result is safe.
IMAGE_NEGATIVE_PROMPT = (
    "sexual content, sexual acts, nudity, pornography, erotic content, sexualized minors, "
    "sexual abuse, exploitation, graphic violence, blood, gore, dismemberment, corpses, "
    "dead bodies, dead animals, torture, self-harm, suicide, animal cruelty, "
    "drug use, illegal drugs, alcohol, smoking, hate symbols, hateful content, "
    "horror, frightening imagery, weapons, profanity, "
    "blur, blurry, ugly, bad anatomy, lack of details, deformed, low contrast, "
    "3D, photo, photorealistic, multiple heads, limbs of different lengths, "
    "side view, background, objects"
)
IMAGE_POSITIVE_GUIDANCE = (
    "Child-appropriate educational illustration, fully clothed characters, peaceful activity, "
    "friendly expressions, clear details, balanced anatomy, readable shapes."
)

# Deliberately bounded lexical screening, not semantic moderation. Whole words
# avoid accidental matches inside e.g. 'bloodhound'. Negations are not interpreted.
_EXPLICIT_TERMS = (
    "sexual acts",
    "sexual content",
    "sexualized minors",
    "pornography",
    "porn",
    "nudity",
    "nude",
    "naked",
    "sex",
    "gore",
    "blood",
    "bloody",
    "corpse",
    "corpses",
    "dead body",
    "dead bodies",
    "dead animal",
    "dismemberment",
    "torture",
    "suicide",
    "self-harm",
    "animal cruelty",
    "sexual abuse",
    "cocaine",
    "heroin",
    "rape",
    "pornografia",
    "desnudo",
    "desnuda",
    "desnudos",
    "desnudas",
    "sexo",
    "actos sexuales",
    "contenido sexual",
    "sangre",
    "sangriento",
    "cadaver",
    "cadaveres",
    "cuerpo muerto",
    "animales muertos",
    "desmembramiento",
    "tortura",
    "suicidio",
    "autolesion",
    "maltrato animal",
    "abuso sexual",
    "cocaina",
    "heroina",
    "violacion",
)


def _strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [text for item in value.values() for text in _strings(item)]
    if isinstance(value, list):
        return [text for item in value for text in _strings(item)]
    return []


def validate_image_content(value: Any) -> None:
    """Reject explicit terms without claiming semantic or output moderation."""
    for text in _strings(value):
        normalized = unicodedata.normalize("NFKD", text.casefold())
        normalized = "".join(c for c in normalized if not unicodedata.combining(c))
        normalized = re.sub(r"\s+", " ", normalized)
        if any(
            re.search(r"(?<!\w)" + re.escape(term) + r"(?!\w)", normalized)
            for term in _EXPLICIT_TERMS
        ):
            raise AppError(
                "La solicitud incluye contenido explícito no permitido para recursos infantiles. "
                "Reformula la descripción en términos apropiados para niños.",
                code="inappropriate_image_request",
                status_code=422,
            )


def validate_music_duration(payload: dict[str, Any]) -> int:
    """Reject rather than silently truncate requested music, including legacy jobs."""
    value = payload.get("Duration")
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or not MIN_MUSIC_SECONDS <= value <= MAX_MUSIC_SECONDS
    ):
        raise AppError(
            "La duración musical debe ser un entero entre 30 y 210 segundos.",
            code="invalid_music_duration",
            status_code=422,
        )
    return value

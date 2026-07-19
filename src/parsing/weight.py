from __future__ import annotations

import re

from beartype import beartype
from pydantic import BaseModel, Field, ValidationError

# Примеры: "75", "75.5 кг", "вес 82,3"
_WEIGHT_PATTERN = re.compile(
    r"(?i)(?:вес(?:е|а|ом)?\s*[:=]?\s*)?(\d{2,3}(?:[.,]\d{1,2})?)\s*(?:кг|kg)?",
)


class ParsedWeight(BaseModel):
    """Валидный вес тела (кг) после разбора текста пользователя."""

    weight: float = Field(ge=40, le=140)


@beartype
def parse_weight_kg(text: str) -> float | None:
    """Извлечь вес в кг из текста; None, если не найден или вне границ."""
    match = _WEIGHT_PATTERN.search(text.strip())
    if match is None:
        return None
    raw_number = match.group(1).replace(",", ".")
    try:
        parsed = ParsedWeight(weight=float(raw_number))
    except (ValidationError, ValueError):
        return None
    return parsed.weight

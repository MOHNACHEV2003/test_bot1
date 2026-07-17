from __future__ import annotations

import re

from beartype import beartype
from pydantic import BaseModel, Field, ValidationError, field_validator

# Имя: буквы (в т.ч. кириллица), пробел, дефис, апостроф
_NAME_PATTERN = re.compile(r"^[A-Za-zА-Яа-яЁё\s\-']+$")


class ParsedName(BaseModel):
    """Имя после валидации."""

    name: str = Field(min_length=1, max_length=50)

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        """Обрезать пробелы и проверить допустимые символы."""
        cleaned = " ".join(value.split())
        if not cleaned or not _NAME_PATTERN.fullmatch(cleaned):
            msg = "Некорректное имя"
            raise ValueError(msg)
        return cleaned


class ParsedAge(BaseModel):
    """Возраст после валидации."""

    age: int = Field(ge=10, le=100)


class ParsedWeight(BaseModel):
    """Вес в кг после валидации."""

    weight_kg: float = Field(gt=20, lt=400)


@beartype
def parse_name(raw: str) -> str | None:
    """Разобрать имя; None при ошибке."""
    try:
        return ParsedName(name=raw).name
    except ValidationError:
        return None


@beartype
def parse_age(raw: str) -> int | None:
    """Разобрать возраст; None при ошибке."""
    try:
        return ParsedAge(age=int(raw.strip())).age
    except (ValidationError, ValueError):
        return None


@beartype
def parse_weight(raw: str) -> float | None:
    """Разобрать вес (кг); None при ошибке."""
    normalized = raw.strip().replace(",", ".")
    try:
        return ParsedWeight(weight_kg=float(normalized)).weight_kg
    except (ValidationError, ValueError):
        return None

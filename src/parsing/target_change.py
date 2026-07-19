from __future__ import annotations

from beartype import beartype
from pydantic import BaseModel, Field, ValidationError, field_validator


class ParsedChangeReason(BaseModel):
    """Причина ручной смены нормы."""

    reason: str = Field(min_length=5, max_length=500)

    @field_validator("reason")
    @classmethod
    def normalize_reason(cls, value: str) -> str:
        """Обрезать пробелы по краям."""
        cleaned = " ".join(value.split())
        if len(cleaned) < 5:
            msg = "Слишком коротко"
            raise ValueError(msg)
        return cleaned


class ParsedTargetKcal(BaseModel):
    """Целевые килокалории."""

    kcal: int = Field(ge=800, le=6000)


class ParsedMacroGrams(BaseModel):
    """Граммы белка или жира."""

    grams: int = Field(ge=1, le=999)


@beartype
def parse_change_reason(raw: str) -> str | None:
    """Разобрать причину смены нормы; None при ошибке."""
    try:
        return ParsedChangeReason(reason=raw).reason
    except ValidationError:
        return None


@beartype
def parse_target_kcal(raw: str) -> int | None:
    """Разобрать целевые ккал; None при ошибке."""
    try:
        return ParsedTargetKcal(kcal=int(raw.strip())).kcal
    except (ValidationError, ValueError):
        return None


@beartype
def parse_macro_grams(raw: str) -> int | None:
    """Разобрать граммы белка/жира; None при ошибке."""
    try:
        return ParsedMacroGrams(grams=int(raw.strip())).grams
    except (ValidationError, ValueError):
        return None


@beartype
def calc_carbs_from_kcal_pf(*, kcal: int, proteins_g: int, fats_g: int) -> int | None:
    """Углеводы из остатка ккал; None, если белок+жир уже превышают ккал или carbs вне 1–999."""
    used = proteins_g * 4 + fats_g * 9
    if used > kcal:
        return None
    carbs = int(round((kcal - used) / 4.0))
    if carbs < 1 or carbs > 999:
        return None
    return carbs

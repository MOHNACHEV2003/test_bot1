from __future__ import annotations

import re
from datetime import datetime, timezone

from beartype import beartype
from pydantic import BaseModel, Field, ValidationError, model_validator

# Формат (старый slash): id/user_id/weight/proteins/fats/carbs/datetime
# Формат (/add_date, combined): weight/proteins/fats/carbs
# Формат БЖУ (кнопка): белки жиры углеводы — разделители пробел / , / ; / .
# Ккал не вводятся: считаются как белки×4 + углеводы×4 + жиры×9.
# id и user_id в сообщении игнорируются.
# Пустое значение или «-» означает NULL.

# Три целых через точку: 1.1.1 (не путать с десятичными 1.5)
_DOT_INT_MACROS = re.compile(r"^\s*(\d+)\.(\d+)\.(\d+)\s*$")


class ParsedDailyEntry(BaseModel):
    """Строка дневника после разбора формата с разделителем '/'."""

    weight: float | None = Field(default=None, gt=5, lt=500)
    proteins: int | None = Field(default=None, ge=0, le=1000)
    fats: int | None = Field(default=None, ge=0, le=1000)
    carbs: int | None = Field(default=None, ge=0, le=2000)
    entry_datetime: datetime | None = None

    @model_validator(mode="after")
    def at_least_one_metric(self) -> ParsedDailyEntry:
        """Проверить, что передано хотя бы одно измерение."""
        if all(
            value is None for value in (self.weight, self.proteins, self.fats, self.carbs)
        ):
            msg = "Нужно хотя бы одно из полей: weight, proteins, fats, carbs"
            raise ValueError(msg)
        return self


class ParsedMacros(BaseModel):
    """Тройка БЖУ после разбора строки с гибкими разделителями."""

    proteins: int = Field(ge=0, le=1000)
    fats: int = Field(ge=0, le=1000)
    carbs: int = Field(ge=0, le=2000)


@beartype
def calc_kkals_from_macros(
    proteins: int | None,
    fats: int | None,
    carbs: int | None,
) -> int | None:
    """Посчитать ккал из БЖУ: 1г белка/углевода = 4, 1г жира = 9. None, если БЖУ нет."""
    if proteins is None and fats is None and carbs is None:
        return None
    protein_g = 0 if proteins is None else proteins
    fat_g = 0 if fats is None else fats
    carb_g = 0 if carbs is None else carbs
    return protein_g * 4 + carb_g * 4 + fat_g * 9


@beartype
def _parse_optional_float(raw: str) -> float | None:
    """Разобрать float или NULL из ячейки."""
    value = raw.strip()
    if value in {"", "-"}:
        return None
    return float(value.replace(",", "."))


@beartype
def _parse_optional_int(raw: str) -> int | None:
    """Разобрать int или NULL из ячейки."""
    value = raw.strip()
    if value in {"", "-"}:
        return None
    return int(float(value.replace(",", ".")))


@beartype
def _parse_entry_datetime(raw: str) -> datetime | None:
    """Разобрать дату/время: ISO, ДД.ММ.ГГГГ или ДД.ММ (год — текущий)."""
    value = raw.strip()
    if value in {"", "-"}:
        return None

    for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            parsed = datetime.strptime(value, fmt)
            if parsed.tzinfo is None:
                return parsed.replace(tzinfo=timezone.utc)
            return parsed
        except ValueError:
            continue

    try:
        parsed = datetime.strptime(value, "%d.%m.%Y")
        return parsed.replace(tzinfo=timezone.utc)
    except ValueError:
        pass

    try:
        parsed = datetime.strptime(value, "%d.%m")
        return parsed.replace(year=datetime.now(tz=timezone.utc).year, tzinfo=timezone.utc)
    except ValueError:
        return None


@beartype
def _split_macros_parts(text: str) -> list[str] | None:
    """Разбить строку БЖУ на 3 части по ; / пробелу / запятой / точке."""
    stripped = text.strip()
    if not stripped:
        return None

    # Порядок важен: «1,5 2,5 3» — сначала пробел (дробь с запятой внутри поля).
    if ";" in stripped:
        parts = [part.strip() for part in stripped.split(";")]
    elif len(stripped.split()) == 3:
        parts = stripped.split()
    elif stripped.count(",") == 2:
        parts = [part.strip() for part in stripped.split(",")]
    else:
        dot_match = _DOT_INT_MACROS.fullmatch(stripped)
        if dot_match is None:
            return None
        parts = [dot_match.group(1), dot_match.group(2), dot_match.group(3)]

    if len(parts) != 3:
        return None
    return parts


@beartype
def _parse_macro_grams(raw: str) -> int | None:
    """Разобрать целое число граммов; дробь (1,5 / 1.5) — ошибка."""
    value = raw.strip()
    if value in {"", "-"}:
        return None
    number = float(value.replace(",", "."))
    as_int = int(number)
    if abs(number - as_int) > 1e-9:
        return None
    return as_int


@beartype
def parse_macros_line(text: str) -> ParsedMacros | None:
    """Разобрать БЖУ: «1 1 1», «1,1,1», «1.1.1», «1;1;1» (только целые граммы)."""
    parts = _split_macros_parts(text)
    if parts is None:
        return None
    try:
        proteins = _parse_macro_grams(parts[0])
        fats = _parse_macro_grams(parts[1])
        carbs = _parse_macro_grams(parts[2])
        if proteins is None or fats is None or carbs is None:
            return None
        return ParsedMacros(proteins=proteins, fats=fats, carbs=carbs)
    except (ValidationError, ValueError, TypeError):
        return None


@beartype
def parse_nutrition_line(text: str) -> ParsedDailyEntry | None:
    """Разобрать строку вес/белки/жиры/углеводы (дата и ккал задаются отдельно)."""
    parts = [part.strip() for part in text.strip().split("/")]
    if len(parts) != 4:
        return None

    try:
        weight = _parse_optional_float(parts[0])
        proteins = _parse_optional_int(parts[1])
        fats = _parse_optional_int(parts[2])
        carbs = _parse_optional_int(parts[3])
        return ParsedDailyEntry(
            weight=weight,
            proteins=proteins,
            fats=fats,
            carbs=carbs,
            entry_datetime=None,
        )
    except (ValueError, TypeError):
        return None


@beartype
def parse_daily_entry_line(text: str) -> ParsedDailyEntry | None:
    """Разобрать строку id/user_id/weight/proteins/fats/carbs/datetime."""
    parts = [part.strip() for part in text.strip().split("/")]
    if len(parts) != 7:
        return None

    # parts[0], parts[1] — id и user_id из сообщения, в БД не используем
    try:
        weight = _parse_optional_float(parts[2])
        proteins = _parse_optional_int(parts[3])
        fats = _parse_optional_int(parts[4])
        carbs = _parse_optional_int(parts[5])
        entry_datetime = _parse_entry_datetime(parts[6])
        return ParsedDailyEntry(
            weight=weight,
            proteins=proteins,
            fats=fats,
            carbs=carbs,
            entry_datetime=entry_datetime,
        )
    except (ValueError, TypeError):
        return None

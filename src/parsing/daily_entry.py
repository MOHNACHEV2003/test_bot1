from __future__ import annotations

from datetime import datetime, timezone

from beartype import beartype
from pydantic import BaseModel, Field, model_validator

# Формат сообщения: id/user_id/weight/proteins/fats/carbs/kkals/datetime
# id и user_id в сообщении игнорируются:
#   id — автоинкремент в БД,
#   user_id — берётся из таблицы users по telegram_id.
# Пустое значение или «-» означает NULL.


class ParsedDailyEntry(BaseModel):
    """Строка дневника после разбора формата с разделителем '/'."""

    weight: float | None = Field(default=None, gt=5, lt=500)
    proteins: int | None = Field(default=None, ge=0, le=1000)
    fats: int | None = Field(default=None, ge=0, le=1000)
    carbs: int | None = Field(default=None, ge=0, le=2000)
    kkals: int | None = Field(default=None, ge=0, le=20000)
    entry_datetime: datetime | None = None

    @model_validator(mode="after")
    def at_least_one_metric(self) -> ParsedDailyEntry:
        """Проверить, что передано хотя бы одно измерение."""
        if all(
            value is None
            for value in (self.weight, self.proteins, self.fats, self.carbs, self.kkals)
        ):
            msg = "Нужно хотя бы одно из полей: weight, proteins, fats, carbs, kkals"
            raise ValueError(msg)
        return self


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
def parse_nutrition_line(text: str) -> ParsedDailyEntry | None:
    """Разобрать строку вес/белки/жиры/углеводы/ккал (дата задаётся отдельно)."""
    parts = [part.strip() for part in text.strip().split("/")]
    if len(parts) != 5:
        return None

    try:
        weight = _parse_optional_float(parts[0])
        proteins = _parse_optional_int(parts[1])
        fats = _parse_optional_int(parts[2])
        carbs = _parse_optional_int(parts[3])
        kkals = _parse_optional_int(parts[4])
        return ParsedDailyEntry(
            weight=weight,
            proteins=proteins,
            fats=fats,
            carbs=carbs,
            kkals=kkals,
            entry_datetime=None,
        )
    except (ValueError, TypeError):
        return None


@beartype
def parse_daily_entry_line(text: str) -> ParsedDailyEntry | None:
    """Разобрать строку id/user_id/weight/proteins/fats/carbs/kkals/datetime."""
    parts = [part.strip() for part in text.strip().split("/")]
    if len(parts) != 8:
        return None

    # parts[0], parts[1] — id и user_id из сообщения, в БД не используем
    try:
        weight = _parse_optional_float(parts[2])
        proteins = _parse_optional_int(parts[3])
        fats = _parse_optional_int(parts[4])
        carbs = _parse_optional_int(parts[5])
        kkals = _parse_optional_int(parts[6])
        entry_datetime = _parse_entry_datetime(parts[7])
        return ParsedDailyEntry(
            weight=weight,
            proteins=proteins,
            fats=fats,
            carbs=carbs,
            kkals=kkals,
            entry_datetime=entry_datetime,
        )
    except (ValueError, TypeError):
        return None

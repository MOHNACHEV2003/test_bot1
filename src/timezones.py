from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone

from beartype import beartype


@dataclass(frozen=True, slots=True)
class TimezoneOption:
    """Один вариант часового пояса для кнопки выбора."""

    offset_minutes: int
    city_example: str

    @property
    def button_label(self) -> str:
        """Текст кнопки: UTC±H (City)."""
        return f"{format_utc_offset(self.offset_minutes)} ({self.city_example})"


# Дефолт при регистрации (позже — смена в настройках).
MOSCOW_UTC_OFFSET_MINUTES: int = 3 * 60

# Часовые пояса России (фиксированные смещения, без DST).
TIMEZONE_OPTIONS: tuple[TimezoneOption, ...] = (
    TimezoneOption(2 * 60, "Калининград"),
    TimezoneOption(MOSCOW_UTC_OFFSET_MINUTES, "Москва"),
    TimezoneOption(4 * 60, "Самара"),
    TimezoneOption(5 * 60, "Екатеринбург"),
    TimezoneOption(6 * 60, "Омск"),
    TimezoneOption(7 * 60, "Красноярск"),
    TimezoneOption(8 * 60, "Иркутск"),
    TimezoneOption(9 * 60, "Якутск"),
    TimezoneOption(10 * 60, "Владивосток"),
    TimezoneOption(11 * 60, "Магадан"),
    TimezoneOption(12 * 60, "Камчатка"),
)

_KNOWN_OFFSETS: frozenset[int] = frozenset(item.offset_minutes for item in TIMEZONE_OPTIONS)


@beartype
def format_utc_offset(offset_minutes: int) -> str:
    """Собрать строку вида UTC+3 или UTC+5:30."""
    sign = "+" if offset_minutes >= 0 else "-"
    absolute = abs(offset_minutes)
    hours, minutes = divmod(absolute, 60)
    if minutes == 0:
        return f"UTC{sign}{hours}"
    return f"UTC{sign}{hours}:{minutes:02d}"


@beartype
def is_known_offset(offset_minutes: int) -> bool:
    """Проверить, что смещение есть в нашем списке."""
    return offset_minutes in _KNOWN_OFFSETS


@beartype
def timezone_from_offset(offset_minutes: int) -> timezone:
    """Fixed-offset tzinfo для «сегодня/вчера» в поясе пользователя."""
    return timezone(timedelta(minutes=offset_minutes))


@beartype
def local_today(offset_minutes: int) -> date:
    """Текущая календарная дата в выбранном UTC-смещении."""
    return datetime.now(tz=timezone_from_offset(offset_minutes)).date()


@beartype
def local_yesterday(offset_minutes: int) -> date:
    """Вчерашняя дата в выбранном UTC-смещении."""
    return local_today(offset_minutes) - timedelta(days=1)


@beartype
def format_date_ru(value: date) -> str:
    """Дата для сообщений пользователю: ДД.ММ.ГГГГ."""
    return value.strftime("%d.%m.%Y")


@beartype
def local_month_bounds(offset_minutes: int) -> tuple[datetime, datetime]:
    """Начало текущего месяца и начало следующего в поясе пользователя."""
    today = local_today(offset_minutes)
    tz = timezone_from_offset(offset_minutes)
    month_start = datetime(today.year, today.month, 1, tzinfo=tz)
    if today.month == 12:
        month_end = datetime(today.year + 1, 1, 1, tzinfo=tz)
    else:
        month_end = datetime(today.year, today.month + 1, 1, tzinfo=tz)
    return month_start, month_end


@beartype
def local_day_bounds(chosen: date, offset_minutes: int) -> tuple[datetime, datetime]:
    """Начало выбранного дня и начало следующего в поясе пользователя."""
    tz = timezone_from_offset(offset_minutes)
    day_start = datetime.combine(chosen, time.min, tzinfo=tz)
    day_end = datetime.combine(chosen + timedelta(days=1), time.min, tzinfo=tz)
    return day_start, day_end

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, timedelta

from aiogram.enums import ButtonStyle
from aiogram.filters.callback_data import CallbackData
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from beartype import beartype

from src.timezones import TIMEZONE_OPTIONS


class DayTzCb(CallbackData, prefix="day_tz"):
    """Callback выбора часового пояса (смещение в минутах от UTC)."""

    offset_min: int


class DayQuickDateCb(CallbackData, prefix="day_qd"):
    """Быстрый выбор даты: day_offset 0=сегодня … 4=сегодня−4; -1=другая запись."""

    day_offset: int


class DayYearCb(CallbackData, prefix="day_year"):
    """Callback выбора года для «Другая дата»."""

    year: int


class DayMonthCb(CallbackData, prefix="day_month"):
    """Callback выбора месяца (1–12)."""

    month: int


class DayDayCb(CallbackData, prefix="day_day"):
    """Callback выбора дня месяца."""

    day: int


class DayMetricCb(CallbackData, prefix="day_metric"):
    """Callback выбора типа записи: weight | macros | gym | cabinet."""

    action: str


class DayGymCb(CallbackData, prefix="day_gym"):
    """Отметка тренировки: was=1 была, was=0 не было."""

    was: int


class EditDataCb(CallbackData, prefix="edit_data"):
    """Подменю «Изменить данные»: target | profile."""

    action: str


@dataclass(frozen=True, slots=True)
class DayFieldFlags:
    """Заполненность трёх полей дневной записи."""

    has_weight: bool
    has_macros: bool
    has_gym: bool


_MONTH_LABELS_RU: tuple[str, ...] = (
    "Янв",
    "Фев",
    "Мар",
    "Апр",
    "Май",
    "Июн",
    "Июл",
    "Авг",
    "Сен",
    "Окт",
    "Ноя",
    "Дек",
)


@beartype
def _mark(filled: bool) -> str:
    """Галочка: заполнено / пусто."""
    return "✅" if filled else "❌"


@beartype
def _button_style_for_flags(flags: DayFieldFlags) -> ButtonStyle:
    """Цвет кнопки даты: все заполнены / частично / пусто."""
    filled_count = int(flags.has_weight) + int(flags.has_macros) + int(flags.has_gym)
    if filled_count == 3:
        return ButtonStyle.SUCCESS
    if filled_count == 0:
        return ButtonStyle.DANGER
    return ButtonStyle.PRIMARY


@beartype
def _quick_date_button_text(day: date, day_offset: int, flags: DayFieldFlags) -> str:
    """Текст кнопки быстрой даты с галочками Вес/БЖУ/Тренировка."""
    dm = day.strftime("%d.%m")
    if day_offset == 0:
        prefix = f"Сегодня({dm})"
    elif day_offset == 1:
        prefix = f"Вчера({dm})"
    else:
        prefix = f"({dm})"
    return (
        f"{prefix}: Вес{_mark(flags.has_weight)} "
        f"БЖУ{_mark(flags.has_macros)} "
        f"Тренировка{_mark(flags.has_gym)}"
    )


@beartype
def timezone_inline_keyboard() -> InlineKeyboardMarkup:
    """Кнопки UTC± с примером города (по 2 в ряд)."""
    rows: list[list[InlineKeyboardButton]] = []
    row: list[InlineKeyboardButton] = []
    for option in TIMEZONE_OPTIONS:
        row.append(
            InlineKeyboardButton(
                text=option.button_label,
                callback_data=DayTzCb(offset_min=option.offset_minutes).pack(),
            )
        )
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    return InlineKeyboardMarkup(inline_keyboard=rows)


@beartype
def quick_dates_inline_keyboard(
    today: date,
    flags_by_offset: list[DayFieldFlags],
) -> InlineKeyboardMarkup:
    """Пять цветных дат (сегодня…−4) + «другая запись»."""
    if len(flags_by_offset) != 5:
        raise ValueError(f"Ожидалось 5 статусов, получено {len(flags_by_offset)}")
    rows: list[list[InlineKeyboardButton]] = []
    for day_offset in range(5):
        day = today - timedelta(days=day_offset)
        flags = flags_by_offset[day_offset]
        rows.append(
            [
                InlineKeyboardButton(
                    text=_quick_date_button_text(day, day_offset, flags),
                    callback_data=DayQuickDateCb(day_offset=day_offset).pack(),
                    style=_button_style_for_flags(flags),
                )
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(
                text="📅 Добавить/изменить другую запись",
                callback_data=DayQuickDateCb(day_offset=-1).pack(),
            )
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


@beartype
def edit_data_inline_keyboard() -> InlineKeyboardMarkup:
    """Подменю ЛК «Изменить данные»."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🔥 Изменить значение основного обмена",
                    callback_data=EditDataCb(action="target").pack(),
                )
            ],
            [
                InlineKeyboardButton(
                    text="👤 Изменить личные данные",
                    callback_data=EditDataCb(action="profile").pack(),
                )
            ],
        ]
    )


@beartype
def year_inline_keyboard(years: list[int]) -> InlineKeyboardMarkup:
    """Кнопки выбора года."""
    rows: list[list[InlineKeyboardButton]] = []
    for year in years:
        rows.append(
            [
                InlineKeyboardButton(
                    text=str(year),
                    callback_data=DayYearCb(year=year).pack(),
                )
            ]
        )
    return InlineKeyboardMarkup(inline_keyboard=rows)


@beartype
def month_inline_keyboard() -> InlineKeyboardMarkup:
    """Кнопки месяцев (по 3 в ряд)."""
    rows: list[list[InlineKeyboardButton]] = []
    row: list[InlineKeyboardButton] = []
    for month_index, label in enumerate(_MONTH_LABELS_RU, start=1):
        row.append(
            InlineKeyboardButton(
                text=label,
                callback_data=DayMonthCb(month=month_index).pack(),
            )
        )
        if len(row) == 3:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    return InlineKeyboardMarkup(inline_keyboard=rows)


@beartype
def day_inline_keyboard(year: int, month: int) -> InlineKeyboardMarkup:
    """Кнопки дней месяца (по 7 в ряд, как календарь)."""
    days_in_month = calendar.monthrange(year, month)[1]
    rows: list[list[InlineKeyboardButton]] = []
    row: list[InlineKeyboardButton] = []
    for day in range(1, days_in_month + 1):
        row.append(
            InlineKeyboardButton(
                text=str(day),
                callback_data=DayDayCb(day=day).pack(),
            )
        )
        if len(row) == 7:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    return InlineKeyboardMarkup(inline_keyboard=rows)


@beartype
def metric_choice_inline_keyboard() -> InlineKeyboardMarkup:
    """Кнопки: вес / БЖУ / тренировка / выход в ЛК."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="⚖️ Вес",
                    callback_data=DayMetricCb(action="weight").pack(),
                ),
                InlineKeyboardButton(
                    text="🍽 Б Ж У",
                    callback_data=DayMetricCb(action="macros").pack(),
                ),
            ],
            [
                InlineKeyboardButton(
                    text="🏋️ Тренировка",
                    callback_data=DayMetricCb(action="gym").pack(),
                )
            ],
            [
                InlineKeyboardButton(
                    text="👤 В личный кабинет",
                    callback_data=DayMetricCb(action="cabinet").pack(),
                )
            ],
        ]
    )


@beartype
def gym_choice_inline_keyboard() -> InlineKeyboardMarkup:
    """Была тренировка или нет."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Была",
                    callback_data=DayGymCb(was=1).pack(),
                ),
                InlineKeyboardButton(
                    text="❌ Не было",
                    callback_data=DayGymCb(was=0).pack(),
                ),
            ]
        ]
    )


@beartype
def custom_date_progress(year: int | None, month: int | None) -> str:
    """Подсказка на шагах конструктора Д/М/Г."""
    parts: list[str] = []
    if year is not None:
        parts.append(f"год {year}")
    if month is not None and year is not None:
        parts.append(_MONTH_LABELS_RU[month - 1])
    chosen = ", ".join(parts) if parts else "пока ничего"
    return f"Конструктор даты (выбрано: {chosen})."

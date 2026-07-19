from __future__ import annotations

import calendar

from aiogram.filters.callback_data import CallbackData
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from beartype import beartype

from src.timezones import TIMEZONE_OPTIONS


class DayTzCb(CallbackData, prefix="day_tz"):
    """Callback выбора часового пояса (смещение в минутах от UTC)."""

    offset_min: int


class DayDateMenuCb(CallbackData, prefix="day_menu"):
    """Callback меню даты: yesterday / today / other."""

    action: str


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
    """Callback выбора типа записи: weight | macros."""

    action: str


class DayActionCb(CallbackData, prefix="day_action"):
    """Выбор после ЛК: create_entry | change_target."""

    action: str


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
def entry_action_inline_keyboard() -> InlineKeyboardMarkup:
    """Создать запись или изменить норму основного обмена."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="📝 Создать запись",
                    callback_data=DayActionCb(action="create_entry").pack(),
                )
            ],
            [
                InlineKeyboardButton(
                    text="🔥 Изменить значение основного обмена",
                    callback_data=DayActionCb(action="change_target").pack(),
                )
            ],
        ]
    )


@beartype
def date_menu_inline_keyboard() -> InlineKeyboardMarkup:
    """Три варианта: вчера / сегодня / другая дата."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="Запись на вчера",
                    callback_data=DayDateMenuCb(action="yesterday").pack(),
                )
            ],
            [
                InlineKeyboardButton(
                    text="Запись на сегодня",
                    callback_data=DayDateMenuCb(action="today").pack(),
                )
            ],
            [
                InlineKeyboardButton(
                    text="Другая дата",
                    callback_data=DayDateMenuCb(action="other").pack(),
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
def metric_choice_inline_keyboard(*, show_back_to_cabinet: bool) -> InlineKeyboardMarkup:
    """Кнопки: вес / БЖУ; «В личный кабинет» — только если за день уже есть данные."""
    rows: list[list[InlineKeyboardButton]] = [
        [
            InlineKeyboardButton(
                text="⚖️ Вес",
                callback_data=DayMetricCb(action="weight").pack(),
            ),
            InlineKeyboardButton(
                text="🍽 Б Ж У",
                callback_data=DayMetricCb(action="macros").pack(),
            ),
        ]
    ]
    if show_back_to_cabinet:
        rows.append(
            [
                InlineKeyboardButton(
                    text="👤 В личный кабинет",
                    callback_data=DayMetricCb(action="cabinet").pack(),
                )
            ]
        )
    return InlineKeyboardMarkup(inline_keyboard=rows)


@beartype
def date_menu_prompt(today_label: str, yesterday_label: str) -> str:
    """Текст перед меню выбора даты."""
    return (
        "За какой день заполняем запись?\n\n"
        f"Сегодня у вас: {today_label}\n"
        f"Вчера: {yesterday_label}\n\n"
        "Выберите вариант кнопкой:"
    )


@beartype
def custom_date_progress(year: int | None, month: int | None) -> str:
    """Подсказка на шагах конструктора Д/М/Г."""
    parts: list[str] = []
    if year is not None:
        parts.append(f"год {year}")
    if month is not None and year is not None:
        # month 1..12 → подпись
        parts.append(_MONTH_LABELS_RU[month - 1])
    chosen = ", ".join(parts) if parts else "пока ничего"
    return f"Конструктор даты (выбрано: {chosen})."

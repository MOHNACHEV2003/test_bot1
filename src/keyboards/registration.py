from __future__ import annotations

from aiogram.filters.callback_data import CallbackData
from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)
from beartype import beartype

from src.db.enums import GOAL_LABELS, LIFESTYLE_LABELS, SEX_LABELS, Goal, Lifestyle, Sex
from src.timezones import TIMEZONE_OPTIONS

REGISTER_BUTTON_TEXT = "Зарегистрироваться"


class RegSexCb(CallbackData, prefix="reg_sex"):
    """Callback выбора пола."""

    value: str


class RegLifestyleCb(CallbackData, prefix="reg_life"):
    """Callback выбора образа жизни."""

    value: str


class RegGoalCb(CallbackData, prefix="reg_goal"):
    """Callback выбора цели."""

    value: str


class RegTzCb(CallbackData, prefix="reg_tz"):
    """Callback выбора часового пояса при регистрации."""

    offset_min: int


class RegCleanupCb(CallbackData, prefix="reg_clean"):
    """Callback: удалить или оставить историю чата выше приветствия."""

    action: str  # "delete" | "keep"


@beartype
def register_reply_keyboard() -> ReplyKeyboardMarkup:
    """Клавиатура со стартовой кнопкой регистрации."""
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=REGISTER_BUTTON_TEXT)]],
        resize_keyboard=True,
        one_time_keyboard=True,
    )


@beartype
def sex_inline_keyboard() -> InlineKeyboardMarkup:
    """Две кнопки выбора пола."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=SEX_LABELS[Sex.MALE],
                    callback_data=RegSexCb(value=Sex.MALE.value).pack(),
                ),
                InlineKeyboardButton(
                    text=SEX_LABELS[Sex.FEMALE],
                    callback_data=RegSexCb(value=Sex.FEMALE.value).pack(),
                ),
            ]
        ]
    )


@beartype
def lifestyle_inline_keyboard() -> InlineKeyboardMarkup:
    """Четыре варианта образа жизни (от неактивного к активному)."""
    rows: list[list[InlineKeyboardButton]] = []
    for lifestyle in Lifestyle:
        rows.append(
            [
                InlineKeyboardButton(
                    text=LIFESTYLE_LABELS[lifestyle],
                    callback_data=RegLifestyleCb(value=lifestyle.value).pack(),
                )
            ]
        )
    return InlineKeyboardMarkup(inline_keyboard=rows)


@beartype
def goal_inline_keyboard() -> InlineKeyboardMarkup:
    """Четыре варианта цели."""
    rows: list[list[InlineKeyboardButton]] = []
    for goal in Goal:
        rows.append(
            [
                InlineKeyboardButton(
                    text=GOAL_LABELS[goal],
                    callback_data=RegGoalCb(value=goal.value).pack(),
                )
            ]
        )
    return InlineKeyboardMarkup(inline_keyboard=rows)


@beartype
def timezone_inline_keyboard() -> InlineKeyboardMarkup:
    """Кнопки UTC± с примером города (шаг регистрации)."""
    rows: list[list[InlineKeyboardButton]] = []
    row: list[InlineKeyboardButton] = []
    for option in TIMEZONE_OPTIONS:
        row.append(
            InlineKeyboardButton(
                text=option.button_label,
                callback_data=RegTzCb(offset_min=option.offset_minutes).pack(),
            )
        )
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    return InlineKeyboardMarkup(inline_keyboard=rows)


@beartype
def cleanup_choice_inline_keyboard() -> InlineKeyboardMarkup:
    """Кнопки: удалить историю выше или оставить."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="❌ Удалить диалог выше",
                    callback_data=RegCleanupCb(action="delete").pack(),
                )
            ],
            [
                InlineKeyboardButton(
                    text="✅ Оставить диалог",
                    callback_data=RegCleanupCb(action="keep").pack(),
                )
            ],
        ]
    )

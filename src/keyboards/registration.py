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

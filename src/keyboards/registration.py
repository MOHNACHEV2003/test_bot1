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


class RegBadHabitsCb(CallbackData, prefix="reg_habits"):
    """Callback: есть ли вредные привычки (алкоголь / курение)."""

    value: str  # "yes" | "no"


class RegEditCb(CallbackData, prefix="reg_edit"):
    """Правка уже введённых полей: open | field | back."""

    action: str
    field: str = ""


EDIT_FIELD_LABELS: dict[str, str] = {
    "name": "Имя",
    "sex": "Пол",
    "age": "Возраст",
    "lifestyle": "Образ жизни",
    "goal": "Цель",
    "weight": "Вес",
    "height": "Рост",
    "bad_habits": "Вредные привычки",
}


@beartype
def register_reply_keyboard() -> ReplyKeyboardMarkup:
    """Клавиатура со стартовой кнопкой регистрации."""
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=REGISTER_BUTTON_TEXT)]],
        resize_keyboard=True,
        one_time_keyboard=True,
    )


@beartype
def sex_inline_keyboard(*, with_edit: bool = False) -> InlineKeyboardMarkup:
    """Две кнопки выбора пола; опционально кнопка правки."""
    rows: list[list[InlineKeyboardButton]] = [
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
    if with_edit:
        rows.append(_edit_data_button_row())
    return InlineKeyboardMarkup(inline_keyboard=rows)


@beartype
def lifestyle_inline_keyboard(*, with_edit: bool = False) -> InlineKeyboardMarkup:
    """Варианты образа жизни; опционально кнопка правки данных."""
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
    if with_edit:
        rows.append(_edit_data_button_row())
    return InlineKeyboardMarkup(inline_keyboard=rows)


@beartype
def goal_inline_keyboard(*, with_edit: bool = False) -> InlineKeyboardMarkup:
    """Варианты цели; опционально кнопка правки данных."""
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
    if with_edit:
        rows.append(_edit_data_button_row())
    return InlineKeyboardMarkup(inline_keyboard=rows)


@beartype
def bad_habits_inline_keyboard(*, with_edit: bool = False) -> InlineKeyboardMarkup:
    """Да/Нет по вредным привычкам; опционально кнопка правки."""
    rows: list[list[InlineKeyboardButton]] = [
        [
            InlineKeyboardButton(
                text="Да",
                callback_data=RegBadHabitsCb(value="yes").pack(),
            ),
            InlineKeyboardButton(
                text="Нет",
                callback_data=RegBadHabitsCb(value="no").pack(),
            ),
        ]
    ]
    if with_edit:
        rows.append(_edit_data_button_row())
    return InlineKeyboardMarkup(inline_keyboard=rows)


@beartype
def _edit_data_button_row() -> list[InlineKeyboardButton]:
    """Строка с кнопкой «Изменить данные о пользователе»."""
    return [
        InlineKeyboardButton(
            text="✏️ Изменить данные о пользователе",
            callback_data=RegEditCb(action="open").pack(),
        )
    ]


@beartype
def edit_fields_inline_keyboard(fields: list[str]) -> InlineKeyboardMarkup:
    """Список уже заполненных полей для повторного ввода."""
    rows: list[list[InlineKeyboardButton]] = []
    for field in fields:
        label = EDIT_FIELD_LABELS.get(field, field)
        rows.append(
            [
                InlineKeyboardButton(
                    text=label,
                    callback_data=RegEditCb(action="field", field=field).pack(),
                )
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(
                text="« Назад",
                callback_data=RegEditCb(action="back").pack(),
            )
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


@beartype
def greeting_edit_inline_keyboard() -> InlineKeyboardMarkup:
    """Кнопка правки данных на промежуточном приветствии."""
    return InlineKeyboardMarkup(inline_keyboard=[_edit_data_button_row()])

from __future__ import annotations

from aiogram.filters.callback_data import CallbackData
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from beartype import beartype


class CabinetCb(CallbackData, prefix="cab"):
    """Callback кнопок личного кабинета."""

    action: str  # "stats" | "bonus" | "subscription"


@beartype
def cabinet_inline_keyboard() -> InlineKeyboardMarkup:
    """Inline-кнопки под сообщением личного кабинета."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="📊 Моя статистика",
                    callback_data=CabinetCb(action="stats").pack(),
                )
            ],
            [
                InlineKeyboardButton(
                    text="🤝 Бонус за друга",
                    callback_data=CabinetCb(action="bonus").pack(),
                )
            ],
            [
                InlineKeyboardButton(
                    text="💳 Управление подпиской",
                    callback_data=CabinetCb(action="subscription").pack(),
                )
            ],
        ]
    )

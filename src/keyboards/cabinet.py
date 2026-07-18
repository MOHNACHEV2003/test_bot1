from __future__ import annotations

from aiogram.filters.callback_data import CallbackData
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from beartype import beartype

from src.db.models import User


class CabinetCb(CallbackData, prefix="cab"):
    """Callback кнопок личного кабинета."""

    action: str  # "add_entry" | "stats" | "bonus" | "subscription"


@beartype
def format_cabinet_text(user: User, days_with_us: int) -> str:
    """Собрать текст карточки личного кабинета."""
    subscription = "Активна" if user.subscription_active else "Не активна"
    return (
        f"<u>Это личный кабинет, {user.name}</u>\n"
        f"├🆔 id: {user.telegram_id}\n"
        f"├⏱ следите за здоровьем с нами: {days_with_us} дн.\n"
        f"├💳 Подписка: {subscription}\n"
        f"└💵 Баланс: {user.balance}₽"
    )


@beartype
def cabinet_inline_keyboard() -> InlineKeyboardMarkup:
    """Inline-кнопки под сообщением личного кабинета."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✍️ Сделать запись",
                    callback_data=CabinetCb(action="add_entry").pack(),
                )
            ],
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

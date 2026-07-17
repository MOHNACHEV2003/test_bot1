from __future__ import annotations

from aiogram.types import KeyboardButton, ReplyKeyboardMarkup
from beartype import beartype

# Тексты кнопок = то, что Telegram пришлёт как message.text при нажатии
BTN_SUBSCRIBE = "💵 Приобрести подписку"
BTN_CABINET = "👤 Личный кабинет"
BTN_ABOUT = "💎 О боте"
BTN_SUPPORT = "🆘 Частные вопросы и Поддержка"
BTN_INVITE = "👥 Пригласить друга"

MAIN_MENU_BUTTONS: frozenset[str] = frozenset(
    {BTN_SUBSCRIBE, BTN_CABINET, BTN_ABOUT, BTN_SUPPORT, BTN_INVITE}
)


@beartype
def main_menu_keyboard() -> ReplyKeyboardMarkup:
    """Постоянное меню внизу чата: 1 широкая + два ряда по 2 кнопки."""
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=BTN_SUBSCRIBE)],
            [KeyboardButton(text=BTN_CABINET), KeyboardButton(text=BTN_ABOUT)],
            [KeyboardButton(text=BTN_SUPPORT), KeyboardButton(text=BTN_INVITE)],
        ],
        resize_keyboard=True,
        is_persistent=True,
    )

from __future__ import annotations

import logging

from aiogram import Bot
from aiogram.filters.callback_data import CallbackData
from aiogram.fsm.context import FSMContext
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Message
from beartype import beartype

from src.db.models import User

logger = logging.getLogger(__name__)

# FSM-ключ: id сообщений-карточек ЛК, чтобы удалять старые при новом открытии
CABINET_MSG_IDS_KEY = "cabinet_message_ids"


class CabinetCb(CallbackData, prefix="cab"):
    """Callback кнопок личного кабинета."""

    action: str  # "add_entry" | "stats" | "bonus" | "subscription"


@beartype
def format_cabinet_text(user: User, days_with_us: int) -> str:
    """Собрать текст карточки личного кабинета."""
    subscription = "Активна" if user.subscription_active else "Не активна"
    return (
        f"<u>Твой личный кабинет, {user.name}</u>\n"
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


@beartype
async def get_cabinet_message_ids(state: FSMContext) -> list[int]:
    """Вернуть id ранее отправленных карточек ЛК."""
    data = await state.get_data()
    raw = data.get(CABINET_MSG_IDS_KEY, [])
    if not isinstance(raw, list):
        return []
    return [item for item in raw if isinstance(item, int)]


@beartype
async def set_cabinet_message_ids(state: FSMContext, message_ids: list[int]) -> None:
    """Сохранить id актуальных карточек ЛК в FSM."""
    await state.update_data({CABINET_MSG_IDS_KEY: sorted(set(message_ids))})


@beartype
async def preserve_cabinet_message_ids(state: FSMContext) -> list[int]:
    """Прочитать id карточек ЛК до state.clear()."""
    return await get_cabinet_message_ids(state)


@beartype
async def restore_cabinet_message_ids(state: FSMContext, message_ids: list[int]) -> None:
    """Вернуть id карточек ЛК после state.clear()."""
    if message_ids:
        await set_cabinet_message_ids(state, message_ids)


@beartype
async def _delete_message_ids(bot: Bot, chat_id: int, message_ids: list[int]) -> None:
    """Удалить сообщения пакетами (best effort)."""
    if not message_ids:
        return
    unique_ids = sorted(set(message_ids))
    chunk_size = 100
    for offset in range(0, len(unique_ids), chunk_size):
        chunk = unique_ids[offset : offset + chunk_size]
        try:
            await bot.delete_messages(chat_id=chat_id, message_ids=chunk)
        except Exception:
            logger.debug(
                "Пакетное удаление карточек ЛК не удалось chat_id=%s (%s шт.)",
                chat_id,
                len(chunk),
            )
            for message_id in chunk:
                try:
                    await bot.delete_message(chat_id=chat_id, message_id=message_id)
                except Exception:
                    logger.debug(
                        "Не удалось удалить карточку ЛК message_id=%s chat_id=%s",
                        message_id,
                        chat_id,
                    )


@beartype
async def publish_cabinet_card(
    bot: Bot,
    chat_id: int,
    state: FSMContext,
    user: User,
    days_with_us: int,
    *,
    also_delete_message_ids: list[int] | None = None,
) -> Message:
    """Показать новую карточку ЛК и удалить старые карточки (+ доп. сообщения)."""
    old_cabinet_ids = await get_cabinet_message_ids(state)
    extra = also_delete_message_ids if also_delete_message_ids is not None else []

    sent = await bot.send_message(
        chat_id=chat_id,
        text=format_cabinet_text(user, days_with_us),
        parse_mode="HTML",
        reply_markup=cabinet_inline_keyboard(),
    )

    to_delete = [mid for mid in (old_cabinet_ids + extra) if mid != sent.message_id]
    await _delete_message_ids(bot, chat_id, to_delete)
    await set_cabinet_message_ids(state, [sent.message_id])
    return sent

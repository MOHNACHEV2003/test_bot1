from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import Literal

from aiogram import Bot
from aiogram.filters.callback_data import CallbackData
from aiogram.fsm.context import FSMContext
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Message
from beartype import beartype

from src.db.models import DailyEntry, User
from src.db.repository import list_daily_entries_between
from src.db.session import get_session_factory
from src.timezones import (
    MOSCOW_UTC_OFFSET_MINUTES,
    local_day_bounds,
    local_today,
    timezone_from_offset,
)
from src.ui.context_messages import (
    get_context_message_ids,
    publish_context_message,
    set_context_message_ids,
)

logger = logging.getLogger(__name__)

# Совместимость: ключ больше не пишется напрямую, чтение идёт через context.
CABINET_MSG_IDS_KEY = "cabinet_message_ids"

DayFillStatus = Literal["full", "partial", "empty"]

_STATUS_EMOJI: dict[DayFillStatus, str] = {
    "full": "🟩",
    "partial": "🟨",
    "empty": "🟥",
}


class CabinetCb(CallbackData, prefix="cab"):
    """Callback кнопок личного кабинета."""

    action: str  # "add_entry" | "stats" | "bonus" | "subscription"


@beartype
def _day_has_weight(entry: DailyEntry) -> bool:
    """Есть ли в записи вес."""
    return entry.weight is not None


@beartype
def _day_has_macros(entry: DailyEntry) -> bool:
    """Есть ли в записи хотя бы одно поле БЖУ."""
    return entry.proteins is not None or entry.fats is not None or entry.carbs is not None


@beartype
def day_fill_status(entry: DailyEntry | None) -> DayFillStatus:
    """Статус заполненности дня: оба блока / один / пусто."""
    if entry is None:
        return "empty"
    has_weight = _day_has_weight(entry)
    has_macros = _day_has_macros(entry)
    if has_weight and has_macros:
        return "full"
    if has_weight or has_macros:
        return "partial"
    return "empty"


@beartype
def _day_fill_status_from_entries(entries: list[DailyEntry]) -> DayFillStatus:
    """Статус дня по всем строкам за этот день (OR по весу и БЖУ)."""
    if not entries:
        return "empty"
    has_weight = any(_day_has_weight(entry) for entry in entries)
    has_macros = any(_day_has_macros(entry) for entry in entries)
    if has_weight and has_macros:
        return "full"
    if has_weight or has_macros:
        return "partial"
    return "empty"


@beartype
def format_week_entries_block(today: date, statuses: list[DayFillStatus]) -> str:
    """Заголовок окна 7 дней и строка цветных квадратиков."""
    if len(statuses) != 7:
        raise ValueError(f"Ожидалось 7 статусов, получено {len(statuses)}")
    window_start = today - timedelta(days=6)
    range_label = f"{window_start.strftime('%d.%m')}-{today.strftime('%d.%m')}"
    squares = "".join(_STATUS_EMOJI[status] for status in statuses)
    return (
        f"Ваши записи о питании за последние 7 дней ({range_label})\n"
        f"{squares}"
    )


@beartype
def format_cabinet_text(user: User, days_with_us: int, week_block: str) -> str:
    """Собрать текст карточки личного кабинета."""
    subscription = "Активна" if user.subscription_active else "Не активна"
    return (
        f"<u>Твой личный кабинет, {user.name}</u>\n"
        f"├🆔 id: {user.telegram_id}\n"
        f"├⏱ следите за здоровьем с нами: {days_with_us} дн.\n"
        f"├💳 Подписка: {subscription}\n"
        f"├💵 Баланс: {user.balance}₽\n"
        f"{week_block}"
    )


@beartype
async def _load_week_statuses(user: User) -> tuple[date, list[DayFillStatus]]:
    """Загрузить статусы заполненности за сегодня и 6 предыдущих дней."""
    offset = (
        user.utc_offset_minutes
        if user.utc_offset_minutes is not None
        else MOSCOW_UTC_OFFSET_MINUTES
    )
    today = local_today(offset)
    window_start = today - timedelta(days=6)
    range_start, _ = local_day_bounds(window_start, offset)
    _, range_end = local_day_bounds(today, offset)

    empty_week: list[DayFillStatus] = ["empty"] * 7
    try:
        session_factory = get_session_factory()
        async with session_factory() as session:
            rows = await list_daily_entries_between(
                session, user.id, range_start, range_end
            )
    except Exception:
        logger.exception(
            "ЛК: не удалось загрузить записи за 7 дней user_id=%s",
            user.id,
        )
        return today, empty_week

    tz = timezone_from_offset(offset)
    by_date: dict[date, list[DailyEntry]] = {}
    for entry in rows:
        local_date = entry.datetime_.astimezone(tz).date()
        by_date.setdefault(local_date, []).append(entry)

    statuses: list[DayFillStatus] = []
    for day_offset in range(7):
        day = window_start + timedelta(days=day_offset)
        statuses.append(_day_fill_status_from_entries(by_date.get(day, [])))
    return today, statuses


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
    """Вернуть id активной карточки ЛК (через общий context)."""
    return await get_context_message_ids(state)


@beartype
async def set_cabinet_message_ids(state: FSMContext, message_ids: list[int]) -> None:
    """Сохранить id карточки ЛК в общий context."""
    await set_context_message_ids(state, message_ids)


@beartype
async def preserve_cabinet_message_ids(state: FSMContext) -> list[int]:
    """Прочитать id карточки ЛК до state.clear()."""
    return await get_cabinet_message_ids(state)


@beartype
async def restore_cabinet_message_ids(state: FSMContext, message_ids: list[int]) -> None:
    """Вернуть id карточки ЛК после state.clear()."""
    if message_ids:
        await set_cabinet_message_ids(state, message_ids)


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
    """Показать новую карточку ЛК и удалить предыдущее контекстное окно."""
    today, statuses = await _load_week_statuses(user)
    week_block = format_week_entries_block(today, statuses)
    return await publish_context_message(
        bot,
        chat_id,
        state,
        format_cabinet_text(user, days_with_us, week_block),
        reply_markup=cabinet_inline_keyboard(),
        parse_mode="HTML",
        also_delete=also_delete_message_ids,
    )

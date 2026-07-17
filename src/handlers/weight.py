from __future__ import annotations

import logging

from aiogram import Router
from aiogram.types import Message
from beartype import beartype

from src.db.repository import save_daily_entry
from src.db.session import get_session_factory
from src.parsing.daily_entry import parse_daily_entry_line

logger = logging.getLogger(__name__)

router = Router(name="weight")

_HELP_TEXT = (
    "Формат записи (8 полей через /):\n"
    "id/user_id/weight/proteins/fats/carbs/kkals/datetime\n"
    "Пример: 1/725185309/70.2/119/99/186/2292/11.07.2026\n"
    "Пустое поле или «-» = нет данных. id в сообщении не используется (берётся из БД)."
)


@router.message()
@beartype
async def weight_handler(message: Message) -> None:
    """Принять строку дневника, сохранить в БД и подтвердить приём."""
    if not message.text:
        await message.answer(_HELP_TEXT)
        return

    user = message.from_user
    if user is None:
        await message.answer("Не удалось определить пользователя.")
        return

    parsed = parse_daily_entry_line(message.text)
    if parsed is None:
        await message.answer(_HELP_TEXT)
        return

    session_factory = get_session_factory()
    try:
        async with session_factory() as session:
            entry = await save_daily_entry(
                session=session,
                user_id=parsed.user_id,
                weight=parsed.weight,
                proteins=parsed.proteins,
                fats=parsed.fats,
                carbs=parsed.carbs,
                kkals=parsed.kkals,
                entry_datetime=parsed.entry_datetime,
            )
    except Exception:
        logger.exception("Не удалось сохранить запись для telegram_user_id=%s", user.id)
        await message.answer("Не удалось сохранить данные. Попробуйте ещё раз.")
        return

    logger.info("Запись принята через бота: db_id=%s from telegram_user_id=%s", entry.id, user.id)
    await message.answer("сведения приняты")

from __future__ import annotations

import logging

from aiogram import F, Router
from aiogram.types import Message
from beartype import beartype

from src.db.repository import get_user_by_telegram_id, save_daily_entry
from src.db.session import get_session_factory
from src.parsing.daily_entry import parse_daily_entry_line

logger = logging.getLogger(__name__)

router = Router(name="weight")

_HELP_TEXT = (
    "Чтобы внести питание за день: команда «Добавить дату» (/add_date).\n\n"
    "Либо старый формат (7 полей через /):\n"
    "id/user_id/weight/proteins/fats/carbs/datetime\n"
    "Пример: 1/-/70.2/119/99/186/11.07.2026\n"
    "Ккал считаются сами: белки×4 + углеводы×4 + жиры×9."
)


@router.message(F.text, ~F.text.startswith("/"))
@beartype
async def weight_handler(message: Message) -> None:
    """Принять строку дневника (не команды), сохранить в БД и подтвердить приём."""
    # Команды (/add_date и др.) обрабатывают другие роутеры — сюда не пускаем
    if not message.text:
        await message.answer(_HELP_TEXT)
        return

    telegram_user = message.from_user
    if telegram_user is None:
        await message.answer("Не удалось определить пользователя.")
        return

    parsed = parse_daily_entry_line(message.text)
    if parsed is None:
        await message.answer(_HELP_TEXT)
        return

    session_factory = get_session_factory()
    try:
        async with session_factory() as session:
            db_user = await get_user_by_telegram_id(session, telegram_user.id)
            if db_user is None:
                await message.answer("Сначала /start и регистрация.")
                return

            entry = await save_daily_entry(
                session=session,
                user_id=db_user.id,
                weight=parsed.weight,
                proteins=parsed.proteins,
                fats=parsed.fats,
                carbs=parsed.carbs,
                entry_datetime=parsed.entry_datetime,
            )
    except Exception:
        logger.exception(
            "Не удалось сохранить запись для telegram_user_id=%s",
            telegram_user.id,
        )
        await message.answer("Не удалось сохранить данные. Попробуйте ещё раз.")
        return

    logger.info(
        "Запись принята: entry_id=%s user_id=%s telegram_id=%s",
        entry.id,
        entry.user_id,
        telegram_user.id,
    )
    await message.answer("сведения приняты")

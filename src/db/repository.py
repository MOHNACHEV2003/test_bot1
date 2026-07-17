from __future__ import annotations

import logging
from datetime import datetime

from beartype import beartype
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models import DailyEntry

logger = logging.getLogger(__name__)


@beartype
async def save_daily_entry(
    session: AsyncSession,
    user_id: int,
    weight: float | None = None,
    proteins: int | None = None,
    fats: int | None = None,
    carbs: int | None = None,
    kkals: int | None = None,
    entry_datetime: datetime | None = None,
) -> DailyEntry:
    """Сохранить дневную запись (вес и/или БЖУ/ккал) в базу данных."""
    entry = DailyEntry(
        user_id=user_id,
        weight=weight,
        proteins=proteins,
        fats=fats,
        carbs=carbs,
        kkals=kkals,
    )
    if entry_datetime is not None:
        entry.datetime_ = entry_datetime
    session.add(entry)
    try:
        await session.commit()
        await session.refresh(entry)
    except Exception:
        await session.rollback()
        logger.exception("Ошибка сохранения записи user_id=%s", user_id)
        raise
    logger.info(
        "Сохранена запись id=%s user_id=%s weight=%s proteins=%s fats=%s carbs=%s kkals=%s datetime=%s",
        entry.id,
        entry.user_id,
        entry.weight,
        entry.proteins,
        entry.fats,
        entry.carbs,
        entry.kkals,
        entry.datetime_,
    )
    return entry

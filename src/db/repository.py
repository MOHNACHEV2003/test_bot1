from __future__ import annotations

import logging
from datetime import datetime

from beartype import beartype
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.admin import is_admin_telegram_id
from src.db.enums import Goal, Lifestyle, Sex
from src.db.models import DailyEntry, User
from src.parsing.daily_entry import calc_kkals_from_macros

logger = logging.getLogger(__name__)


@beartype
async def get_user_by_telegram_id(session: AsyncSession, telegram_id: int) -> User | None:
    """Найти пользователя по Telegram ID."""
    result = await session.execute(select(User).where(User.telegram_id == telegram_id))
    return result.scalar_one_or_none()


@beartype
async def delete_user_by_telegram_id(session: AsyncSession, telegram_id: int) -> bool:
    """Удалить пользователя и связанные записи дневника. True, если был удалён."""
    user = await get_user_by_telegram_id(session, telegram_id)
    if user is None:
        return False
    try:
        await session.delete(user)
        await session.commit()
    except Exception:
        await session.rollback()
        logger.exception("Ошибка удаления пользователя telegram_id=%s", telegram_id)
        raise
    logger.info("Удалён пользователь telegram_id=%s (id=%s)", telegram_id, user.id)
    return True


@beartype
async def create_user(
    session: AsyncSession,
    telegram_id: int,
    name: str,
    age: int,
    sex: Sex,
    weight_kg: float,
    lifestyle: Lifestyle,
    goal: Goal,
    utc_offset_minutes: int,
) -> User:
    """Создать профиль пользователя после регистрации."""
    is_admin = is_admin_telegram_id(telegram_id)
    user = User(
        telegram_id=telegram_id,
        name=name,
        age=age,
        sex=sex.value,
        weight_kg=weight_kg,
        lifestyle=lifestyle.value,
        goal=goal.value,
        utc_offset_minutes=utc_offset_minutes,
        adm=is_admin,
    )
    session.add(user)
    try:
        await session.commit()
        await session.refresh(user)
    except Exception:
        await session.rollback()
        logger.exception("Ошибка сохранения пользователя telegram_id=%s", telegram_id)
        raise
    logger.info(
        "Создан пользователь id=%s telegram_id=%s name=%s age=%s sex=%s weight=%s "
        "lifestyle=%s goal=%s utc_offset_minutes=%s adm=%s",
        user.id,
        user.telegram_id,
        user.name,
        user.age,
        user.sex,
        user.weight_kg,
        user.lifestyle,
        user.goal,
        user.utc_offset_minutes,
        user.adm,
    )
    return user


@beartype
async def update_user_utc_offset(
    session: AsyncSession,
    telegram_id: int,
    utc_offset_minutes: int,
) -> User | None:
    """Сохранить выбранный часовой пояс пользователя. None, если профиля нет."""
    user = await get_user_by_telegram_id(session, telegram_id)
    if user is None:
        return None
    user.utc_offset_minutes = utc_offset_minutes
    try:
        await session.commit()
        await session.refresh(user)
    except Exception:
        await session.rollback()
        logger.exception(
            "Ошибка сохранения utc_offset telegram_id=%s offset=%s",
            telegram_id,
            utc_offset_minutes,
        )
        raise
    logger.info(
        "Сохранён utc_offset_minutes=%s для telegram_id=%s (user_id=%s)",
        utc_offset_minutes,
        telegram_id,
        user.id,
    )
    return user


@beartype
async def save_daily_entry(
    session: AsyncSession,
    user_id: int,
    weight: float | None = None,
    proteins: int | None = None,
    fats: int | None = None,
    carbs: int | None = None,
    entry_datetime: datetime | None = None,
) -> DailyEntry:
    """Сохранить дневную запись; ккал считаются из БЖУ автоматически."""
    kkals = calc_kkals_from_macros(proteins, fats, carbs)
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

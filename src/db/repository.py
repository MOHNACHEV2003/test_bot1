from __future__ import annotations

import logging
from datetime import datetime, time, timedelta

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
def daily_entry_has_data(entry: DailyEntry) -> bool:
    """Есть ли в записи вес или хотя бы одно поле БЖУ."""
    return (
        entry.weight is not None
        or entry.proteins is not None
        or entry.fats is not None
        or entry.carbs is not None
    )


@beartype
async def list_daily_entries_for_day(
    session: AsyncSession,
    user_id: int,
    day_start: datetime,
    day_end: datetime,
) -> list[DailyEntry]:
    """Все записи пользователя за локальный день (по возрастанию id)."""
    result = await session.execute(
        select(DailyEntry)
        .where(
            DailyEntry.user_id == user_id,
            DailyEntry.datetime_ >= day_start,
            DailyEntry.datetime_ < day_end,
        )
        .order_by(DailyEntry.id.asc())
    )
    return list(result.scalars().all())


@beartype
async def count_daily_entries_for_day(
    session: AsyncSession,
    user_id: int,
    day_start: datetime,
    day_end: datetime,
) -> int:
    """Сколько записей у пользователя в полуинтервале [day_start, day_end)."""
    rows = await list_daily_entries_for_day(session, user_id, day_start, day_end)
    return len(rows)


@beartype
async def get_daily_entry_for_day(
    session: AsyncSession,
    user_id: int,
    day_start: datetime,
    day_end: datetime,
) -> DailyEntry | None:
    """Единственная запись за день после слияния дублей; None если пусто."""
    rows = await list_daily_entries_for_day(session, user_id, day_start, day_end)
    if not rows:
        return None
    if len(rows) == 1:
        return rows[0]
    # На всякий случай сливаем старые дубли в одну строку.
    return await _merge_day_rows(session, rows)


@beartype
async def _merge_day_rows(session: AsyncSession, rows: list[DailyEntry]) -> DailyEntry:
    """Оставить первую запись, перенести в неё актуальные поля, удалить остальные."""
    primary = rows[0]
    for other in rows[1:]:
        if other.weight is not None:
            primary.weight = other.weight
        if other.proteins is not None or other.fats is not None or other.carbs is not None:
            primary.proteins = other.proteins
            primary.fats = other.fats
            primary.carbs = other.carbs
            primary.kkals = other.kkals
        await session.delete(other)
    await session.flush()
    return primary


@beartype
async def upsert_daily_entry(
    session: AsyncSession,
    user_id: int,
    day_start: datetime,
    day_end: datetime,
    entry_datetime: datetime,
    *,
    weight: float | None = None,
    set_weight: bool = False,
    proteins: int | None = None,
    fats: int | None = None,
    carbs: int | None = None,
    set_macros: bool = False,
) -> DailyEntry:
    """Создать или обновить единственную запись за день (вес и/или БЖУ)."""
    if not set_weight and not set_macros:
        msg = "upsert_daily_entry: нужен set_weight и/или set_macros"
        raise ValueError(msg)

    rows = await list_daily_entries_for_day(session, user_id, day_start, day_end)
    try:
        if not rows:
            entry = DailyEntry(
                user_id=user_id,
                weight=weight if set_weight else None,
                proteins=proteins if set_macros else None,
                fats=fats if set_macros else None,
                carbs=carbs if set_macros else None,
                kkals=calc_kkals_from_macros(proteins, fats, carbs) if set_macros else None,
                datetime_=entry_datetime,
            )
            session.add(entry)
        else:
            entry = await _merge_day_rows(session, rows) if len(rows) > 1 else rows[0]
            entry.datetime_ = entry_datetime
            if set_weight:
                entry.weight = weight
            if set_macros:
                entry.proteins = proteins
                entry.fats = fats
                entry.carbs = carbs
                entry.kkals = calc_kkals_from_macros(proteins, fats, carbs)

        await session.commit()
        await session.refresh(entry)
    except Exception:
        await session.rollback()
        logger.exception("Ошибка upsert записи user_id=%s", user_id)
        raise

    logger.info(
        "Upsert записи id=%s user_id=%s weight=%s proteins=%s fats=%s carbs=%s kkals=%s datetime=%s",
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
    """Сохранить дневную запись; при указанной дате — upsert на этот день."""
    if entry_datetime is not None:
        tzinfo = entry_datetime.tzinfo
        day = entry_datetime.date()
        day_start = datetime.combine(day, time.min, tzinfo=tzinfo)
        day_end = day_start + timedelta(days=1)
        set_weight = weight is not None
        set_macros = proteins is not None or fats is not None or carbs is not None
        if not set_weight and not set_macros:
            msg = "Нужно хотя бы вес или БЖУ"
            raise ValueError(msg)
        return await upsert_daily_entry(
            session,
            user_id,
            day_start,
            day_end,
            entry_datetime,
            weight=weight,
            set_weight=set_weight,
            proteins=proteins,
            fats=fats,
            carbs=carbs,
            set_macros=set_macros,
        )

    kkals = calc_kkals_from_macros(proteins, fats, carbs)
    entry = DailyEntry(
        user_id=user_id,
        weight=weight,
        proteins=proteins,
        fats=fats,
        carbs=carbs,
        kkals=kkals,
    )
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

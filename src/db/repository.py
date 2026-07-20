from __future__ import annotations

import logging
from datetime import datetime, time, timedelta

from beartype import beartype
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.admin import is_admin_telegram_id
from src.db.enums import Goal, Lifestyle, Sex
from src.db.models import DailyEntry, RegistrationProgress, TargetChangeLog, User
from src.parsing.daily_entry import calc_kkals_from_macros

logger = logging.getLogger(__name__)

_TARGET_CHANGES_PER_MONTH: int = 2


@beartype
async def get_user_by_telegram_id(session: AsyncSession, telegram_id: int) -> User | None:
    """Найти пользователя по Telegram ID."""
    result = await session.execute(select(User).where(User.telegram_id == telegram_id))
    return result.scalar_one_or_none()


@beartype
async def get_registration_progress(
    session: AsyncSession,
    user_id: int,
) -> RegistrationProgress | None:
    """Найти прогресс регистрации по user_id."""
    result = await session.execute(
        select(RegistrationProgress).where(RegistrationProgress.user_id == user_id)
    )
    return result.scalar_one_or_none()


@beartype
async def is_registration_complete(session: AsyncSession, telegram_id: int) -> bool:
    """True, если обе фазы регистрации завершены."""
    user = await get_user_by_telegram_id(session, telegram_id)
    if user is None:
        return False
    progress = await get_registration_progress(session, user.id)
    return progress is not None and progress.finish_2nd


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
async def create_user_phase1(
    session: AsyncSession,
    telegram_id: int,
    name: str,
    age: int,
    sex: Sex,
    lifestyle: Lifestyle,
    goal: Goal,
    utc_offset_minutes: int,
) -> User:
    """Создать профиль после 1-й фазы (без веса/роста) и отметить finish_1st."""
    is_admin = is_admin_telegram_id(telegram_id)
    user = User(
        telegram_id=telegram_id,
        name=name,
        age=age,
        sex=sex.value,
        weight_kg=None,
        height_cm=None,
        has_bad_habits=None,
        target_kcal=None,
        target_proteins=None,
        target_fats=None,
        target_carbs=None,
        lifestyle=lifestyle.value,
        goal=goal.value,
        utc_offset_minutes=utc_offset_minutes,
        adm=is_admin,
    )
    session.add(user)
    try:
        await session.flush()
        session.add(
            RegistrationProgress(
                user_id=user.id,
                finish_1st=True,
                finish_2nd=False,
            )
        )
        await session.commit()
        await session.refresh(user)
    except Exception:
        await session.rollback()
        logger.exception("Ошибка сохранения фазы 1 telegram_id=%s", telegram_id)
        raise
    logger.info(
        "Фаза 1: user id=%s telegram_id=%s name=%s age=%s sex=%s lifestyle=%s goal=%s adm=%s",
        user.id,
        user.telegram_id,
        user.name,
        user.age,
        user.sex,
        user.lifestyle,
        user.goal,
        user.adm,
    )
    return user


@beartype
async def complete_user_phase2(
    session: AsyncSession,
    telegram_id: int,
    *,
    name: str,
    age: int,
    sex: Sex,
    lifestyle: Lifestyle,
    goal: Goal,
    weight_kg: float,
    height_cm: int,
    has_bad_habits: bool,
    target_kcal: int,
    target_proteins: int,
    target_fats: int,
    target_carbs: int,
) -> User | None:
    """Дописать фазу 2, обновить поля профиля и отметить finish_2nd."""
    user = await get_user_by_telegram_id(session, telegram_id)
    if user is None:
        return None
    progress = await get_registration_progress(session, user.id)
    if progress is None:
        return None

    user.name = name
    user.age = age
    user.sex = sex.value
    user.lifestyle = lifestyle.value
    user.goal = goal.value
    user.weight_kg = weight_kg
    user.height_cm = height_cm
    user.has_bad_habits = has_bad_habits
    user.target_kcal = target_kcal
    user.target_proteins = target_proteins
    user.target_fats = target_fats
    user.target_carbs = target_carbs
    progress.finish_2nd = True

    try:
        await session.commit()
        await session.refresh(user)
    except Exception:
        await session.rollback()
        logger.exception("Ошибка сохранения фазы 2 telegram_id=%s", telegram_id)
        raise
    logger.info(
        "Фаза 2: user id=%s weight=%s height=%s habits=%s target_kcal=%s P=%s F=%s C=%s",
        user.id,
        user.weight_kg,
        user.height_cm,
        user.has_bad_habits,
        user.target_kcal,
        user.target_proteins,
        user.target_fats,
        user.target_carbs,
    )
    return user


@beartype
async def save_header_message_ids(
    session: AsyncSession,
    telegram_id: int,
    *,
    profile_message_id: int,
    targets_message_id: int,
) -> User | None:
    """Сохранить id двух верхних сообщений-шапки после регистрации."""
    user = await get_user_by_telegram_id(session, telegram_id)
    if user is None:
        return None
    user.header_profile_message_id = profile_message_id
    user.header_targets_message_id = targets_message_id
    try:
        await session.commit()
        await session.refresh(user)
    except Exception:
        await session.rollback()
        logger.exception(
            "Ошибка сохранения id шапки telegram_id=%s",
            telegram_id,
        )
        raise
    return user


@beartype
async def count_target_changes_in_month(
    session: AsyncSession,
    user_id: int,
    month_start: datetime,
    month_end: datetime,
) -> int:
    """Сколько ручных смен нормы в полуинтервале [month_start, month_end)."""
    result = await session.execute(
        select(TargetChangeLog).where(
            TargetChangeLog.user_id == user_id,
            TargetChangeLog.created_at >= month_start,
            TargetChangeLog.created_at < month_end,
        )
    )
    return len(list(result.scalars().all()))


@beartype
def target_change_limit() -> int:
    """Лимит ручных смен нормы за календарный месяц."""
    return _TARGET_CHANGES_PER_MONTH


@beartype
async def apply_target_change(
    session: AsyncSession,
    telegram_id: int,
    *,
    reason: str,
    new_kcal: int,
    new_proteins: int,
    new_fats: int,
    new_carbs: int,
) -> User | None:
    """Обновить целевые ккал/БЖУ и записать строку в target_change_log."""
    user = await get_user_by_telegram_id(session, telegram_id)
    if user is None:
        return None

    log = TargetChangeLog(
        user_id=user.id,
        reason=reason,
        old_kcal=user.target_kcal,
        new_kcal=new_kcal,
        old_proteins=user.target_proteins,
        new_proteins=new_proteins,
        old_fats=user.target_fats,
        new_fats=new_fats,
        old_carbs=user.target_carbs,
        new_carbs=new_carbs,
    )
    user.target_kcal = new_kcal
    user.target_proteins = new_proteins
    user.target_fats = new_fats
    user.target_carbs = new_carbs
    session.add(log)
    try:
        await session.commit()
        await session.refresh(user)
    except Exception:
        await session.rollback()
        logger.exception("Ошибка смены нормы telegram_id=%s", telegram_id)
        raise
    logger.info(
        "Смена нормы user_id=%s kcal=%s P=%s F=%s C=%s",
        user.id,
        new_kcal,
        new_proteins,
        new_fats,
        new_carbs,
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
    """Есть ли в записи вес, БЖУ или отметка тренировки."""
    return (
        entry.weight is not None
        or entry.proteins is not None
        or entry.fats is not None
        or entry.carbs is not None
        or entry.gym is not None
    )


@beartype
async def list_daily_entries_for_day(
    session: AsyncSession,
    user_id: int,
    day_start: datetime,
    day_end: datetime,
) -> list[DailyEntry]:
    """Все записи пользователя за локальный день (по возрастанию id)."""
    return await list_daily_entries_between(session, user_id, day_start, day_end)


@beartype
async def list_daily_entries_between(
    session: AsyncSession,
    user_id: int,
    range_start: datetime,
    range_end: datetime,
) -> list[DailyEntry]:
    """Все записи пользователя в полуинтервале [range_start, range_end)."""
    result = await session.execute(
        select(DailyEntry)
        .where(
            DailyEntry.user_id == user_id,
            DailyEntry.datetime_ >= range_start,
            DailyEntry.datetime_ < range_end,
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
        if other.gym is not None:
            primary.gym = other.gym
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
    gym: bool | None = None,
    set_gym: bool = False,
) -> DailyEntry:
    """Создать или обновить единственную запись за день (вес / БЖУ / тренировка)."""
    if not set_weight and not set_macros and not set_gym:
        msg = "upsert_daily_entry: нужен set_weight, set_macros и/или set_gym"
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
                gym=gym if set_gym else None,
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
            if set_gym:
                entry.gym = gym

        await session.commit()
        await session.refresh(entry)
    except Exception:
        await session.rollback()
        logger.exception("Ошибка upsert записи user_id=%s", user_id)
        raise

    logger.info(
        "Upsert записи id=%s user_id=%s weight=%s proteins=%s fats=%s carbs=%s "
        "kkals=%s gym=%s datetime=%s",
        entry.id,
        entry.user_id,
        entry.weight,
        entry.proteins,
        entry.fats,
        entry.carbs,
        entry.kkals,
        entry.gym,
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

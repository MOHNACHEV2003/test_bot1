from __future__ import annotations

import logging
from datetime import date, datetime, time

from aiogram import Bot, F, Router
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message
from beartype import beartype

from src.db.models import DailyEntry, User
from src.db.repository import (
    daily_entry_has_data,
    get_daily_entry_for_day,
    get_user_by_telegram_id,
    upsert_daily_entry,
    update_user_utc_offset,
)
from src.db.session import get_session_factory
from src.keyboards.cabinet import cabinet_inline_keyboard, format_cabinet_text
from src.keyboards.day_entry import (
    DayDateMenuCb,
    DayDayCb,
    DayMetricCb,
    DayMonthCb,
    DayTzCb,
    DayYearCb,
    custom_date_progress,
    date_menu_inline_keyboard,
    date_menu_prompt,
    day_inline_keyboard,
    metric_choice_inline_keyboard,
    month_inline_keyboard,
    timezone_inline_keyboard,
    year_inline_keyboard,
)
from src.parsing.daily_entry import parse_macros_line
from src.parsing.weight import parse_weight_kg
from src.timezones import (
    format_date_ru,
    format_utc_offset,
    is_known_offset,
    local_day_bounds,
    local_today,
    local_yesterday,
    timezone_from_offset,
)

logger = logging.getLogger(__name__)

router = Router(name="day_entry")

_ENTRY_DATE_KEY = "entry_date"
_UTC_OFFSET_KEY = "utc_offset_minutes"
_CUSTOM_YEAR_KEY = "custom_year"
_CUSTOM_MONTH_KEY = "custom_month"

_WEIGHT_HELP = (
    "Введите вес в кг (число, можно с запятой или точкой).\n"
    "Примеры: 70.2   70,2   вес 82"
)

_MACROS_HELP = (
    "Введите белки, жиры и углеводы — три целых числа (граммы).\n"
    "Разделители: пробел, запятая, точка или точка с запятой.\n"
    "Примеры: 119 99 186   119,99,186   119.99.186   119;99;186\n"
    "Ккал считаются сами: белки×4 + углеводы×4 + жиры×9."
)


class DayEntryStates(StatesGroup):
    """Шаги выбора даты и ввода веса или БЖУ."""

    waiting_timezone = State()  # запасной путь, если в профиле ещё нет TZ
    waiting_date_menu = State()
    waiting_custom_year = State()
    waiting_custom_month = State()
    waiting_custom_day = State()
    waiting_metric_choice = State()
    waiting_weight = State()
    waiting_macros = State()


@beartype
def _callback_message(callback: CallbackQuery) -> Message | None:
    """Вернуть Message из callback, если сообщение ещё доступно."""
    if isinstance(callback.message, Message):
        return callback.message
    return None


@beartype
async def _delete_prompt_message(msg: Message) -> None:
    """Удалить промпт-сообщение; если нельзя — хотя бы убрать кнопки."""
    try:
        await msg.delete()
    except Exception:
        logger.warning("Не удалось удалить сообщение message_id=%s", msg.message_id)
        try:
            await msg.edit_reply_markup(reply_markup=None)
        except Exception:
            logger.warning(
                "Не удалось убрать кнопки у message_id=%s",
                msg.message_id,
            )


@beartype
def _custom_years(offset_minutes: int) -> list[int]:
    """Годы для конструктора: прошлый, текущий, следующий (в локальном TZ)."""
    year = local_today(offset_minutes).year
    return [year - 1, year, year + 1]


@beartype
def _entry_datetime(chosen: date, offset_minutes: int) -> datetime:
    """Полдень выбранного дня в поясе пользователя — метка времени записи."""
    return datetime.combine(chosen, time(12, 0), tzinfo=timezone_from_offset(offset_minutes))


@beartype
def _days_since_registration(created_at: datetime) -> int:
    """Сколько полных дней прошло с момента регистрации."""
    from datetime import timezone

    now = datetime.now(timezone.utc)
    created = created_at if created_at.tzinfo is not None else created_at.replace(tzinfo=timezone.utc)
    return max(0, (now - created).days)


@beartype
def _format_day_prompt(entry: DailyEntry | None, chosen: date, offset_minutes: int) -> str:
    """Текст после выбора даты: пусто или одна запись (вес/БЖУ)."""
    label = format_date_ru(chosen)
    if entry is None or not daily_entry_has_data(entry):
        return (
            f"На {label} записей пока нет.\n"
            f"Дата: {label} · {format_utc_offset(offset_minutes)}\n\n"
            "Что заполняем?"
        )

    weight_text = "—" if entry.weight is None else str(entry.weight)
    if entry.proteins is None and entry.fats is None and entry.carbs is None:
        macros_text = "—"
    else:
        proteins = "—" if entry.proteins is None else str(entry.proteins)
        fats = "—" if entry.fats is None else str(entry.fats)
        carbs = "—" if entry.carbs is None else str(entry.carbs)
        macros_text = f"{proteins}/{fats}/{carbs}"

    return (
        f"На {label} уже есть запись:\n"
        f"Вес: {weight_text}  БЖУ: {macros_text}\n"
        "Выйти в ЛК или изменить данные?"
    )


@beartype
async def _load_registered_user(telegram_id: int) -> User | None:
    """Загрузить профиль; None, если нет (на практике шлюз уже отсёк гостей)."""
    session_factory = get_session_factory()
    async with session_factory() as session:
        return await get_user_by_telegram_id(session, telegram_id)


@beartype
async def _load_day_entry(
    *,
    telegram_id: int,
    chosen: date,
    offset_minutes: int,
) -> DailyEntry | None:
    """Единственная запись за день; дубли схлопываются и сохраняются в БД."""
    day_start, day_end = local_day_bounds(chosen, offset_minutes)
    session_factory = get_session_factory()
    try:
        async with session_factory() as session:
            db_user = await get_user_by_telegram_id(session, telegram_id)
            if db_user is None:
                return None
            entry = await get_daily_entry_for_day(session, db_user.id, day_start, day_end)
            # Всегда commit: слияние дублей должно попасть на диск.
            await session.commit()
            return entry
    except Exception:
        logger.exception(
            "Не удалось загрузить запись telegram_id=%s date=%s",
            telegram_id,
            chosen.isoformat(),
        )
        return None


@beartype
async def begin_day_setup(
    *,
    bot: Bot,
    chat_id: int,
    state: FSMContext,
    db_user: User,
) -> None:
    """Открыть конструктор даты (при отсутствии TZ в профиле — сначала пояс)."""
    await state.clear()

    if db_user.utc_offset_minutes is None:
        await state.set_state(DayEntryStates.waiting_timezone)
        await bot.send_message(
            chat_id=chat_id,
            text=(
                "В профиле ещё нет часового пояса.\n"
                "Выберите пояс кнопкой ниже "
                "(или /reset и пройдите регистрацию заново — там тоже будет этот шаг)."
            ),
            reply_markup=timezone_inline_keyboard(),
        )
        return

    offset = db_user.utc_offset_minutes
    await state.update_data({_UTC_OFFSET_KEY: offset})
    await _send_date_menu(bot=bot, chat_id=chat_id, state=state, offset_minutes=offset)


@router.message(Command("add_date"))
@beartype
async def cmd_add_date(message: Message, state: FSMContext) -> None:
    """Команда «Добавить дату»: открыть меню вчера / сегодня / другая дата."""
    user = message.from_user
    if user is None:
        await message.answer("Не удалось определить пользователя.")
        return

    db_user = await _load_registered_user(user.id)
    if db_user is None:
        await message.answer("Сначала /start и регистрация.")
        return

    bot = message.bot
    if bot is None:
        logger.error("Нет bot в /add_date для telegram_id=%s", user.id)
        return

    logger.info("Команда /add_date от telegram_id=%s", user.id)
    await begin_day_setup(
        bot=bot,
        chat_id=message.chat.id,
        state=state,
        db_user=db_user,
    )


@beartype
async def _send_date_menu(
    *,
    bot: Bot,
    chat_id: int,
    state: FSMContext,
    offset_minutes: int,
) -> None:
    """Показать меню «вчера / сегодня / другая дата»."""
    today = local_today(offset_minutes)
    yesterday = local_yesterday(offset_minutes)
    await state.set_state(DayEntryStates.waiting_date_menu)
    await bot.send_message(
        chat_id=chat_id,
        text=date_menu_prompt(format_date_ru(today), format_date_ru(yesterday)),
        reply_markup=date_menu_inline_keyboard(),
    )


@beartype
async def _finish_date_selection(
    *,
    callback: CallbackQuery,
    state: FSMContext,
    offset_minutes: int,
    chosen: date,
) -> None:
    """Сохранить дату, сообщить про существующие данные и предложить Вес / БЖУ."""
    await state.update_data(
        {
            _ENTRY_DATE_KEY: chosen.isoformat(),
            _UTC_OFFSET_KEY: offset_minutes,
            _CUSTOM_YEAR_KEY: None,
            _CUSTOM_MONTH_KEY: None,
        }
    )
    await state.set_state(DayEntryStates.waiting_metric_choice)

    day_entry = await _load_day_entry(
        telegram_id=callback.from_user.id,
        chosen=chosen,
        offset_minutes=offset_minutes,
    )
    show_back = day_entry is not None and daily_entry_has_data(day_entry)
    text = _format_day_prompt(day_entry, chosen, offset_minutes)

    msg = _callback_message(callback)
    if msg is not None:
        await callback.answer()
        await msg.answer(
            text,
            reply_markup=metric_choice_inline_keyboard(show_back_to_cabinet=show_back),
        )
        await _delete_prompt_message(msg)
    else:
        await callback.answer(text, show_alert=True)

    logger.info(
        "Выбрана дата записи telegram_id=%s date=%s offset=%s has_data=%s",
        callback.from_user.id,
        chosen.isoformat(),
        offset_minutes,
        show_back,
    )


@beartype
async def _read_entry_session(
    state: FSMContext,
) -> tuple[date, int] | None:
    """Прочитать выбранную дату и смещение из FSM; None если сессия битая."""
    data = await state.get_data()
    entry_raw = data.get(_ENTRY_DATE_KEY)
    offset_raw = data.get(_UTC_OFFSET_KEY)
    if (
        not isinstance(entry_raw, str)
        or not isinstance(offset_raw, int)
        or isinstance(offset_raw, bool)
    ):
        return None
    try:
        return date.fromisoformat(entry_raw), offset_raw
    except ValueError:
        return None


@beartype
async def _offer_metric_choice_again(message: Message, state: FSMContext, chosen: date) -> None:
    """После сохранения снова предложить Вес / БЖУ и выход в ЛК."""
    await state.set_state(DayEntryStates.waiting_metric_choice)
    await message.answer(
        f"Можно изменить данные за {format_date_ru(chosen)} или вернуться в ЛК.",
        reply_markup=metric_choice_inline_keyboard(show_back_to_cabinet=True),
    )


@beartype
async def _send_cabinet_card(message: Message, user: User) -> None:
    """Показать карточку личного кабинета."""
    await message.answer(
        format_cabinet_text(user, _days_since_registration(user.created_at)),
        parse_mode="HTML",
        reply_markup=cabinet_inline_keyboard(),
    )


@router.callback_query(StateFilter(DayEntryStates.waiting_metric_choice), DayMetricCb.filter())
@beartype
async def process_metric_choice(
    callback: CallbackQuery,
    callback_data: DayMetricCb,
    state: FSMContext,
) -> None:
    """Перейти к вводу веса/БЖУ или вернуться в личный кабинет."""
    msg = _callback_message(callback)

    if callback_data.action == "cabinet":
        await callback.answer()
        if msg is not None:
            await msg.edit_reply_markup(reply_markup=None)
        await state.clear()
        db_user = await _load_registered_user(callback.from_user.id)
        if db_user is None:
            if msg is not None:
                await msg.answer("Сначала /start и регистрация.")
            return
        if msg is not None:
            await _send_cabinet_card(msg, db_user)
        return

    if callback_data.action == "weight":
        await state.set_state(DayEntryStates.waiting_weight)
        await callback.answer()
        if msg is not None:
            await msg.edit_reply_markup(reply_markup=None)
            await msg.answer(_WEIGHT_HELP)
        return

    if callback_data.action == "macros":
        await state.set_state(DayEntryStates.waiting_macros)
        await callback.answer()
        if msg is not None:
            await msg.edit_reply_markup(reply_markup=None)
            await msg.answer(_MACROS_HELP)
        return

    await callback.answer("Неизвестный выбор.", show_alert=True)


@router.message(StateFilter(DayEntryStates.waiting_weight), F.text)
@beartype
async def process_weight_only(message: Message, state: FSMContext) -> None:
    """Принять вес (float) и обновить единственную запись на выбранную дату."""
    if message.text is None:
        await message.answer(_WEIGHT_HELP)
        return
    if message.text.startswith("/"):
        await message.answer("Сейчас жду вес. Чтобы сменить дату — /add_date или ЛК.\n\n" + _WEIGHT_HELP)
        return

    weight = parse_weight_kg(message.text)
    if weight is None:
        await message.answer("Не понял вес.\n\n" + _WEIGHT_HELP)
        return

    session_data = await _read_entry_session(state)
    if session_data is None:
        await message.answer("Сессия сбилась. Нажмите «Сделать запись» в ЛК или /add_date.")
        await state.clear()
        return

    chosen, offset_minutes = session_data
    telegram_user = message.from_user
    if telegram_user is None:
        await message.answer("Не удалось определить пользователя.")
        return

    entry_dt = _entry_datetime(chosen, offset_minutes)
    day_start, day_end = local_day_bounds(chosen, offset_minutes)
    session_factory = get_session_factory()
    try:
        async with session_factory() as session:
            db_user = await get_user_by_telegram_id(session, telegram_user.id)
            if db_user is None:
                await message.answer("Сначала /start и регистрация.")
                await state.clear()
                return
            entry = await upsert_daily_entry(
                session=session,
                user_id=db_user.id,
                day_start=day_start,
                day_end=day_end,
                entry_datetime=entry_dt,
                weight=weight,
                set_weight=True,
            )
    except Exception:
        logger.exception(
            "Не удалось сохранить вес telegram_id=%s date=%s",
            telegram_user.id,
            chosen.isoformat(),
        )
        await message.answer("Не удалось сохранить. Проверьте число и попробуйте ещё раз.")
        return

    logger.info(
        "Вес сохранён entry_id=%s user_id=%s date=%s weight=%s",
        entry.id,
        entry.user_id,
        chosen.isoformat(),
        weight,
    )
    await message.answer(f"Вес {weight} кг за {format_date_ru(chosen)} сохранён.")
    await _offer_metric_choice_again(message, state, chosen)


@router.message(StateFilter(DayEntryStates.waiting_macros), F.text)
@beartype
async def process_macros_only(message: Message, state: FSMContext) -> None:
    """Принять БЖУ и обновить единственную запись на выбранную дату."""
    if message.text is None:
        await message.answer(_MACROS_HELP)
        return
    if message.text.startswith("/"):
        await message.answer(
            "Сейчас жду БЖУ. Чтобы сменить дату — /add_date или ЛК.\n\n" + _MACROS_HELP
        )
        return

    parsed = parse_macros_line(message.text)
    if parsed is None:
        await message.answer("Не понял формат БЖУ.\n\n" + _MACROS_HELP)
        return

    session_data = await _read_entry_session(state)
    if session_data is None:
        await message.answer("Сессия сбилась. Нажмите «Сделать запись» в ЛК или /add_date.")
        await state.clear()
        return

    chosen, offset_minutes = session_data
    telegram_user = message.from_user
    if telegram_user is None:
        await message.answer("Не удалось определить пользователя.")
        return

    entry_dt = _entry_datetime(chosen, offset_minutes)
    day_start, day_end = local_day_bounds(chosen, offset_minutes)
    session_factory = get_session_factory()
    try:
        async with session_factory() as session:
            db_user = await get_user_by_telegram_id(session, telegram_user.id)
            if db_user is None:
                await message.answer("Сначала /start и регистрация.")
                await state.clear()
                return
            entry = await upsert_daily_entry(
                session=session,
                user_id=db_user.id,
                day_start=day_start,
                day_end=day_end,
                entry_datetime=entry_dt,
                proteins=parsed.proteins,
                fats=parsed.fats,
                carbs=parsed.carbs,
                set_macros=True,
            )
    except Exception:
        logger.exception(
            "Не удалось сохранить БЖУ telegram_id=%s date=%s",
            telegram_user.id,
            chosen.isoformat(),
        )
        await message.answer("Не удалось сохранить. Проверьте числа и попробуйте ещё раз.")
        return

    logger.info(
        "БЖУ сохранены entry_id=%s user_id=%s date=%s P=%s F=%s C=%s kkals=%s",
        entry.id,
        entry.user_id,
        chosen.isoformat(),
        parsed.proteins,
        parsed.fats,
        parsed.carbs,
        entry.kkals,
    )
    kkals_text = "—" if entry.kkals is None else str(entry.kkals)
    await message.answer(
        f"БЖУ за {format_date_ru(chosen)}: "
        f"{parsed.proteins}/{parsed.fats}/{parsed.carbs} · ккал {kkals_text}."
    )
    await _offer_metric_choice_again(message, state, chosen)


@router.callback_query(StateFilter(DayEntryStates.waiting_timezone), DayTzCb.filter())
@beartype
async def process_timezone(
    callback: CallbackQuery,
    callback_data: DayTzCb,
    state: FSMContext,
) -> None:
    """Принять часовой пояс, сохранить в БД и показать меню дат."""
    offset = callback_data.offset_min
    if not is_known_offset(offset):
        await callback.answer("Неизвестный пояс. Выберите из списка.", show_alert=True)
        return

    telegram_id = callback.from_user.id
    session_factory = get_session_factory()
    try:
        async with session_factory() as session:
            updated = await update_user_utc_offset(session, telegram_id, offset)
    except Exception:
        logger.exception("Не удалось сохранить TZ telegram_id=%s", telegram_id)
        await callback.answer("Не удалось сохранить пояс. Попробуйте ещё раз.", show_alert=True)
        return

    if updated is None:
        await callback.answer("Сначала /start и регистрация.", show_alert=True)
        await state.clear()
        return

    await state.update_data({_UTC_OFFSET_KEY: offset})
    await callback.answer()
    msg = _callback_message(callback)
    if msg is None or msg.bot is None:
        logger.error("Нет сообщения/bot после выбора TZ telegram_id=%s", telegram_id)
        return

    await msg.edit_reply_markup(reply_markup=None)
    await msg.answer(f"Часовой пояс сохранён: {format_utc_offset(offset)}.")
    await _send_date_menu(
        bot=msg.bot,
        chat_id=msg.chat.id,
        state=state,
        offset_minutes=offset,
    )


@router.callback_query(StateFilter(DayEntryStates.waiting_date_menu), DayDateMenuCb.filter())
@beartype
async def process_date_menu(
    callback: CallbackQuery,
    callback_data: DayDateMenuCb,
    state: FSMContext,
) -> None:
    """Обработать вчера / сегодня / другая дата."""
    data = await state.get_data()
    raw_offset = data.get(_UTC_OFFSET_KEY)
    if not isinstance(raw_offset, int) or isinstance(raw_offset, bool):
        db_user = await _load_registered_user(callback.from_user.id)
        if db_user is None or db_user.utc_offset_minutes is None:
            await callback.answer(
                "Сначала выберите часовой пояс (/add_date или /reset).",
                show_alert=True,
            )
            await state.clear()
            return
        raw_offset = db_user.utc_offset_minutes
        await state.update_data({_UTC_OFFSET_KEY: raw_offset})

    offset = raw_offset
    action = callback_data.action
    msg = _callback_message(callback)

    if action == "yesterday":
        await _finish_date_selection(
            callback=callback,
            state=state,
            offset_minutes=offset,
            chosen=local_yesterday(offset),
        )
        return

    if action == "today":
        await _finish_date_selection(
            callback=callback,
            state=state,
            offset_minutes=offset,
            chosen=local_today(offset),
        )
        return

    if action == "other":
        await state.set_state(DayEntryStates.waiting_custom_year)
        await callback.answer()
        if msg is not None:
            await msg.answer(
                f"{custom_date_progress(None, None)}\nВыберите год:",
                reply_markup=year_inline_keyboard(_custom_years(offset)),
            )
            await _delete_prompt_message(msg)
        return

    await callback.answer("Неизвестный вариант.", show_alert=True)


@router.callback_query(StateFilter(DayEntryStates.waiting_custom_year), DayYearCb.filter())
@beartype
async def process_custom_year(
    callback: CallbackQuery,
    callback_data: DayYearCb,
    state: FSMContext,
) -> None:
    """Принять год и спросить месяц."""
    data = await state.get_data()
    raw_offset = data.get(_UTC_OFFSET_KEY)
    if not isinstance(raw_offset, int) or isinstance(raw_offset, bool):
        await callback.answer("Сессия сбилась. Нажмите /add_date.", show_alert=True)
        await state.clear()
        return

    allowed_years = _custom_years(raw_offset)
    if callback_data.year not in allowed_years:
        await callback.answer("Выберите год из списка.", show_alert=True)
        return

    await state.update_data({_CUSTOM_YEAR_KEY: callback_data.year})
    await state.set_state(DayEntryStates.waiting_custom_month)
    await callback.answer()
    msg = _callback_message(callback)
    if msg is not None:
        await msg.edit_reply_markup(reply_markup=None)
        await msg.answer(
            f"{custom_date_progress(callback_data.year, None)}\nВыберите месяц:",
            reply_markup=month_inline_keyboard(),
        )


@router.callback_query(StateFilter(DayEntryStates.waiting_custom_month), DayMonthCb.filter())
@beartype
async def process_custom_month(
    callback: CallbackQuery,
    callback_data: DayMonthCb,
    state: FSMContext,
) -> None:
    """Принять месяц и спросить день."""
    if callback_data.month < 1 or callback_data.month > 12:
        await callback.answer("Некорректный месяц.", show_alert=True)
        return

    data = await state.get_data()
    raw_year = data.get(_CUSTOM_YEAR_KEY)
    if not isinstance(raw_year, int) or isinstance(raw_year, bool):
        await callback.answer("Сначала выберите год. Нажмите /add_date.", show_alert=True)
        await state.clear()
        return

    await state.update_data({_CUSTOM_MONTH_KEY: callback_data.month})
    await state.set_state(DayEntryStates.waiting_custom_day)
    await callback.answer()
    msg = _callback_message(callback)
    if msg is not None:
        await msg.edit_reply_markup(reply_markup=None)
        await msg.answer(
            f"{custom_date_progress(raw_year, callback_data.month)}\nВыберите день:",
            reply_markup=day_inline_keyboard(raw_year, callback_data.month),
        )


@router.callback_query(StateFilter(DayEntryStates.waiting_custom_day), DayDayCb.filter())
@beartype
async def process_custom_day(
    callback: CallbackQuery,
    callback_data: DayDayCb,
    state: FSMContext,
) -> None:
    """Принять день, собрать date и перейти к выбору Вес / БЖУ."""
    data = await state.get_data()
    raw_offset = data.get(_UTC_OFFSET_KEY)
    raw_year = data.get(_CUSTOM_YEAR_KEY)
    raw_month = data.get(_CUSTOM_MONTH_KEY)
    if (
        not isinstance(raw_offset, int)
        or isinstance(raw_offset, bool)
        or not isinstance(raw_year, int)
        or isinstance(raw_year, bool)
        or not isinstance(raw_month, int)
        or isinstance(raw_month, bool)
    ):
        await callback.answer("Сессия сбилась. Нажмите /add_date.", show_alert=True)
        await state.clear()
        return

    try:
        chosen = date(raw_year, raw_month, callback_data.day)
    except ValueError:
        await callback.answer("Такого дня в этом месяце нет.", show_alert=True)
        return

    if chosen > local_today(raw_offset):
        await callback.answer("Нельзя выбрать будущую дату.", show_alert=True)
        return

    await _finish_date_selection(
        callback=callback,
        state=state,
        offset_minutes=raw_offset,
        chosen=chosen,
    )


@router.message(StateFilter(DayEntryStates))
@beartype
async def day_entry_unexpected_message(message: Message, state: FSMContext) -> None:
    """Напомнить, что делать на текущем шаге конструктора."""
    current = await state.get_state()
    if current == DayEntryStates.waiting_timezone.state:
        await message.answer("Выберите часовой пояс кнопкой под сообщением бота.")
        return
    if current == DayEntryStates.waiting_date_menu.state:
        await message.answer("Выберите дату кнопкой: вчера, сегодня или другая дата.")
        return
    if current in {
        DayEntryStates.waiting_custom_year.state,
        DayEntryStates.waiting_custom_month.state,
        DayEntryStates.waiting_custom_day.state,
    }:
        await message.answer("Продолжите выбор даты кнопками (год → месяц → день).")
        return
    if current == DayEntryStates.waiting_metric_choice.state:
        await message.answer("Выберите кнопкой: Вес, Б Ж У или «В личный кабинет» (если есть).")
        return
    if current == DayEntryStates.waiting_weight.state:
        await message.answer(_WEIGHT_HELP)
        return
    if current == DayEntryStates.waiting_macros.state:
        await message.answer(_MACROS_HELP)
        return
    await message.answer("Нажмите «Сделать запись» в ЛК или /add_date.")

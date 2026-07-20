from __future__ import annotations

import logging
from datetime import date, datetime, time, timedelta

from aiogram import Bot, F, Router
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message
from beartype import beartype

from src.db.models import DailyEntry, User
from src.db.repository import (
    apply_target_change,
    count_target_changes_in_month,
    daily_entry_has_data,
    get_daily_entry_for_day,
    get_user_by_telegram_id,
    list_daily_entries_between,
    target_change_limit,
    upsert_daily_entry,
    update_user_utc_offset,
)
from src.db.session import get_session_factory
from src.keyboards.cabinet import publish_cabinet_card
from src.keyboards.day_entry import (
    DayDayCb,
    DayFieldFlags,
    DayGymCb,
    DayMetricCb,
    DayMonthCb,
    DayQuickDateCb,
    DayTzCb,
    DayYearCb,
    EditDataCb,
    custom_date_progress,
    day_inline_keyboard,
    edit_data_inline_keyboard,
    gym_choice_inline_keyboard,
    metric_choice_inline_keyboard,
    month_inline_keyboard,
    quick_dates_inline_keyboard,
    timezone_inline_keyboard,
    year_inline_keyboard,
)
from src.nutrition.deviation import format_norm_comparison_block, targets_from_user
from src.nutrition.header_text import build_target_kcal_message
from src.parsing.daily_entry import parse_macros_line
from src.parsing.target_change import (
    calc_carbs_from_kcal_pf,
    parse_change_reason,
    parse_macro_grams,
    parse_target_kcal,
)
from src.parsing.weight import parse_weight_kg
from src.timezones import (
    MOSCOW_UTC_OFFSET_MINUTES,
    format_date_ru,
    format_utc_offset,
    is_known_offset,
    local_day_bounds,
    local_month_bounds,
    local_today,
    timezone_from_offset,
)
from src.ui.context_messages import (
    clear_context_messages,
    clear_state_keep_ui,
    delete_message_ids,
    edit_header_targets_message,
    get_day_entry_message_ids,
    get_norm_message_id,
    get_protected_message_ids,
    publish_context_message,
    set_day_entry_message_ids,
    set_norm_message_id,
    sync_header_ids_from_user,
    track_day_entry_message,
)

logger = logging.getLogger(__name__)

router = Router(name="day_entry")

_ENTRY_DATE_KEY = "entry_date"
_UTC_OFFSET_KEY = "utc_offset_minutes"
_CUSTOM_YEAR_KEY = "custom_year"
_CUSTOM_MONTH_KEY = "custom_month"
_TARGET_REASON_KEY = "target_change_reason"
_TARGET_KCAL_KEY = "target_change_kcal"
_TARGET_PROTEIN_KEY = "target_change_protein"

_WEIGHT_HELP = (
    "Введите вес в кг (число, можно с запятой или точкой).\n"
    "Примеры: 70.2   70,2   вес 82"
)

_WEIGHT_ERROR = (
    "Не понял вес. Введите значение от 40 до 140 кг "
    "(число, можно с запятой или точкой).\n"
    "Примеры: 70.2   70,2   вес 82"
)

_MACROS_HELP = (
    "Введите белки, жиры и углеводы — три целых числа (граммы).\n"
    "Разделители: пробел, запятая, точка или точка с запятой.\n"
    "Примеры: 119 99 186   119,99,186   119.99.186   119;99;186\n"
    "Ккал считаются сами: белки×4 + углеводы×4 + жиры×9."
)

_MACROS_ERROR = (
    "Не понял формат БЖУ. Введите три целых числа от 1 до 999 (граммы).\n"
    "Разделители: пробел, запятая, точка или точка с запятой.\n"
    "Примеры: 119 99 186   119,99,186   119.99.186   119;99;186"
)

_TARGET_REASON_HELP = (
    "Уже меняем значение, осталось 2 шага.\n"
    "Пожалуйста, напишите пару слов о том, почему наш расчёт основного обмена "
    "не подошёл вам?"
)

_TARGET_KCAL_HELP = "Введите калорийность, которой будете придерживаться."

_TARGET_PROTEIN_HELP = "Введите количество 🥩БЕЛКА в гр., которое хотите потреблять"

_TARGET_FAT_HELP = (
    "Введите количество 🥑ЖИРОВ в гр., которое хотите потреблять.\n"
    "Количество углеводов рассчитаем автоматически."
)

_TARGET_LIMIT_MSG = (
    "В этом месяце вы изменяли нормы слишком часто.\n"
    "Если на это есть важная причина, напишите в поддержку, мы оперативно решим вопрос"
)


class DayEntryStates(StatesGroup):
    """Шаги выбора даты, ввода веса/БЖУ/тренировки и смены нормы."""

    waiting_timezone = State()  # запасной путь, если в профиле ещё нет TZ
    waiting_quick_dates = State()
    waiting_custom_year = State()
    waiting_custom_month = State()
    waiting_custom_day = State()
    waiting_metric_choice = State()
    waiting_weight = State()
    waiting_macros = State()
    waiting_gym = State()
    waiting_edit_data_menu = State()
    waiting_target_reason = State()
    waiting_target_kcal = State()
    waiting_target_protein = State()
    waiting_target_fat = State()


@beartype
def _callback_message(callback: CallbackQuery) -> Message | None:
    """Вернуть Message из callback, если сообщение ещё доступно."""
    if isinstance(callback.message, Message):
        return callback.message
    return None


@beartype
async def _track_day_message(state: FSMContext, message_id: int) -> None:
    """Запомнить id сообщения, чтобы удалить при выходе в ЛК."""
    await track_day_entry_message(state, message_id)


@beartype
async def _collect_day_message_ids(state: FSMContext) -> list[int]:
    """Собрать накопленные id вспомогательных сообщений записи."""
    return await get_day_entry_message_ids(state)


@beartype
async def _delete_message_ids(
    bot: Bot,
    chat_id: int,
    message_ids: list[int],
    state: FSMContext,
) -> None:
    """Удалить список сообщений пакетами (best effort), шапку не трогаем."""
    protected = await get_protected_message_ids(state)
    await delete_message_ids(bot, chat_id, message_ids, exclude=protected)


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
async def _answer_tracked(
    message: Message,
    state: FSMContext,
    text: str,
    *,
    reply_markup: InlineKeyboardMarkup | None = None,
    parse_mode: str | None = None,
) -> Message:
    """Ответить в чат и запомнить id для очистки."""
    sent = await message.answer(text, reply_markup=reply_markup, parse_mode=parse_mode)
    await _track_day_message(state, sent.message_id)
    return sent


@beartype
async def _bot_send_tracked(
    bot: Bot,
    chat_id: int,
    state: FSMContext,
    text: str,
    *,
    reply_markup: InlineKeyboardMarkup | None = None,
) -> Message:
    """Отправить сообщение от бота и запомнить id для очистки."""
    sent = await bot.send_message(chat_id=chat_id, text=text, reply_markup=reply_markup)
    await _track_day_message(state, sent.message_id)
    return sent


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
def _format_day_prompt(
    entry: DailyEntry | None,
    chosen: date,
    offset_minutes: int,
    *,
    comparison_block: str | None = None,
) -> str:
    """Текст после выбора даты: пусто или одна запись (вес/БЖУ/тренировка)."""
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
    if entry.gym is None:
        gym_text = "—"
    else:
        gym_text = "была" if entry.gym else "не было"

    text = (
        f"На {label} уже есть запись:\n"
        f"Вес: {weight_text}  БЖУ: {macros_text}  Тренировка: {gym_text}\n"
    )
    if comparison_block is not None:
        text += f"\n{comparison_block}\n"
    text += "Выйти в ЛК или изменить данные?"
    return text


@beartype
def _comparison_for_entry(entry: DailyEntry | None, user: User | None) -> str | None:
    """Блок сравнения с нормой, если есть БЖУ дня и норма в профиле."""
    if entry is None or user is None:
        return None
    targets = targets_from_user(user)
    if targets is None:
        return None
    return format_norm_comparison_block(
        actual_kcal=entry.kkals,
        actual_proteins=entry.proteins,
        actual_fats=entry.fats,
        actual_carbs=entry.carbs,
        targets=targets,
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
    """Открыть быстрые даты (при отсутствии TZ в профиле — сначала пояс)."""
    old_day_ids = await get_day_entry_message_ids(state)
    await clear_context_messages(bot, chat_id, state, also_delete=old_day_ids)
    await set_day_entry_message_ids(state, [])
    await clear_state_keep_ui(state, keep_day_entry=False)

    if db_user.utc_offset_minutes is None:
        await state.set_state(DayEntryStates.waiting_timezone)
        await _bot_send_tracked(
            bot,
            chat_id,
            state,
            (
                "В профиле ещё нет часового пояса.\n"
                "Выберите пояс кнопкой ниже "
                "(или /reset и пройдите регистрацию заново — там тоже будет этот шаг)."
            ),
            reply_markup=timezone_inline_keyboard(),
        )
        return

    offset = db_user.utc_offset_minutes
    await state.update_data({_UTC_OFFSET_KEY: offset})
    await _send_quick_dates(
        bot=bot,
        chat_id=chat_id,
        state=state,
        db_user=db_user,
        offset_minutes=offset,
    )


@beartype
async def begin_edit_data_menu(
    *,
    bot: Bot,
    chat_id: int,
    state: FSMContext,
) -> None:
    """Показать подменю «Изменить данные» из ЛК."""
    old_day_ids = await get_day_entry_message_ids(state)
    await clear_context_messages(bot, chat_id, state, also_delete=old_day_ids)
    await set_day_entry_message_ids(state, [])
    await clear_state_keep_ui(state, keep_day_entry=False)
    await state.set_state(DayEntryStates.waiting_edit_data_menu)
    await _bot_send_tracked(
        bot,
        chat_id,
        state,
        "Что хотите изменить?",
        reply_markup=edit_data_inline_keyboard(),
    )


@beartype
async def _load_quick_date_flags(
    *,
    user_id: int,
    today: date,
    offset_minutes: int,
) -> list[DayFieldFlags]:
    """Статусы заполненности за сегодня и 4 предыдущих дня."""
    window_start = today - timedelta(days=4)
    range_start, _ = local_day_bounds(window_start, offset_minutes)
    _, range_end = local_day_bounds(today, offset_minutes)
    empty = DayFieldFlags(has_weight=False, has_macros=False, has_gym=False)
    try:
        session_factory = get_session_factory()
        async with session_factory() as session:
            rows = await list_daily_entries_between(
                session, user_id, range_start, range_end
            )
    except Exception:
        logger.exception("Не удалось загрузить записи за 5 дней user_id=%s", user_id)
        return [empty] * 5

    tz = timezone_from_offset(offset_minutes)
    by_date: dict[date, list[DailyEntry]] = {}
    for entry in rows:
        local_date = entry.datetime_.astimezone(tz).date()
        by_date.setdefault(local_date, []).append(entry)

    flags: list[DayFieldFlags] = []
    for day_offset in range(5):
        day = today - timedelta(days=day_offset)
        day_rows = by_date.get(day, [])
        if not day_rows:
            flags.append(empty)
            continue
        has_weight = any(row.weight is not None for row in day_rows)
        has_macros = any(
            row.proteins is not None or row.fats is not None or row.carbs is not None
            for row in day_rows
        )
        has_gym = any(row.gym is not None for row in day_rows)
        flags.append(
            DayFieldFlags(has_weight=has_weight, has_macros=has_macros, has_gym=has_gym)
        )
    return flags


@beartype
async def _send_quick_dates(
    *,
    bot: Bot,
    chat_id: int,
    state: FSMContext,
    db_user: User,
    offset_minutes: int,
) -> None:
    """Показать 5 быстрых дат и кнопку «другая запись»."""
    today = local_today(offset_minutes)
    flags = await _load_quick_date_flags(
        user_id=db_user.id,
        today=today,
        offset_minutes=offset_minutes,
    )
    await state.set_state(DayEntryStates.waiting_quick_dates)
    await _bot_send_tracked(
        bot,
        chat_id,
        state,
        "Выберите день для записи:",
        reply_markup=quick_dates_inline_keyboard(today, flags),
    )


@beartype
async def begin_target_change(
    *,
    bot: Bot,
    chat_id: int,
    telegram_id: int,
    state: FSMContext,
    offset_minutes: int,
) -> None:
    """Старт смены основного обмена (лимит → причина → ккал/БЖУ)."""
    session_factory = get_session_factory()
    try:
        async with session_factory() as session:
            db_user = await get_user_by_telegram_id(session, telegram_id)
            if db_user is None:
                await bot.send_message(chat_id, "Сначала /start и регистрация.")
                await clear_state_keep_ui(state)
                return
            month_start, month_end = local_month_bounds(offset_minutes)
            used = await count_target_changes_in_month(
                session, db_user.id, month_start, month_end
            )
    except Exception:
        logger.exception(
            "Не удалось проверить лимит смены нормы telegram_id=%s",
            telegram_id,
        )
        await bot.send_message(chat_id, "Не удалось проверить лимит. Попробуйте позже.")
        return

    await state.update_data({_UTC_OFFSET_KEY: offset_minutes})
    if used >= target_change_limit():
        await _finish_target_change_ui(
            bot=bot,
            chat_id=chat_id,
            telegram_id=telegram_id,
            state=state,
            summary_text=_TARGET_LIMIT_MSG,
        )
        return

    await state.set_state(DayEntryStates.waiting_target_reason)
    sent = await bot.send_message(chat_id, _TARGET_REASON_HELP)
    await _track_day_message(state, sent.message_id)


@router.message(Command("add_date"))
@beartype
async def cmd_add_date(message: Message, state: FSMContext) -> None:
    """Команда «Добавить дату»: открыть меню быстрых дат."""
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
async def _finish_date_selection(
    *,
    callback: CallbackQuery,
    state: FSMContext,
    offset_minutes: int,
    chosen: date,
) -> None:
    """Сохранить дату, сообщить про существующие данные и предложить метрики."""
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
    db_user = await _load_registered_user(callback.from_user.id)
    text = _format_day_prompt(
        day_entry,
        chosen,
        offset_minutes,
        comparison_block=_comparison_for_entry(day_entry, db_user),
    )

    msg = _callback_message(callback)
    if msg is not None:
        await callback.answer()
        await _track_day_message(state, msg.message_id)
        await _answer_tracked(
            msg,
            state,
            text,
            reply_markup=metric_choice_inline_keyboard(),
        )
        await _delete_prompt_message(msg)
    else:
        await callback.answer(text, show_alert=True)

    logger.info(
        "Выбрана дата записи telegram_id=%s date=%s offset=%s has_data=%s",
        callback.from_user.id,
        chosen.isoformat(),
        offset_minutes,
        day_entry is not None and daily_entry_has_data(day_entry),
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
    """После сохранения снова предложить метрики и выход в ЛК."""
    await state.set_state(DayEntryStates.waiting_metric_choice)
    await _answer_tracked(
        message,
        state,
        f"Можно изменить данные за {format_date_ru(chosen)} или вернуться в ЛК.",
        reply_markup=metric_choice_inline_keyboard(),
    )


@beartype
async def _return_to_cabinet(callback: CallbackQuery, state: FSMContext) -> None:
    """Удалить вспомогательные сообщения записи и старые ЛК; показать новую карточку."""
    msg = _callback_message(callback)
    if msg is not None:
        await _track_day_message(state, msg.message_id)

    day_message_ids = await _collect_day_message_ids(state)
    bot = msg.bot if msg is not None else None
    chat_id = msg.chat.id if msg is not None else None

    await callback.answer()

    if bot is None or chat_id is None:
        await clear_state_keep_ui(state)
        return

    db_user = await _load_registered_user(callback.from_user.id)
    if db_user is None:
        await _delete_message_ids(bot, chat_id, day_message_ids, state)
        await clear_state_keep_ui(state)
        await bot.send_message(chat_id, "Сначала /start и регистрация.")
        return

    await publish_cabinet_card(
        bot,
        chat_id,
        state,
        db_user,
        _days_since_registration(db_user.created_at),
        also_delete_message_ids=day_message_ids,
    )
    await set_day_entry_message_ids(state, [])
    await clear_state_keep_ui(state, keep_day_entry=False)


@beartype
def _format_new_norm_summary(
    *,
    kcal: int,
    proteins_g: int,
    fats_g: int,
    carbs_g: int,
    remaining_changes: int,
) -> str:
    """Итог после смены нормы + сколько попыток осталось в месяце."""
    text = (
        "Ваша новая норма:\n"
        f"🔥 около {kcal} ккал в сутки.\n"
        f"🥩 Белки: {proteins_g} г\n"
        f"🥑 Жиры: {fats_g} г\n"
        f"🍞 Углеводы: {carbs_g} г\n"
    )
    if remaining_changes > 0:
        text += f"Изменить норму в этом месяце можно ещё {remaining_changes} раз."
    else:
        text += _TARGET_LIMIT_MSG
    return text


@beartype
async def _finish_target_change_ui(
    *,
    bot: Bot,
    chat_id: int,
    telegram_id: int,
    state: FSMContext,
    summary_text: str,
    extra_message_ids: list[int] | None = None,
    new_kcal: int | None = None,
    new_proteins: int | None = None,
    new_fats: int | None = None,
    new_carbs: int | None = None,
) -> None:
    """Удалить шаги смены нормы, показать итог и карточку ЛК; обновить шапку."""
    day_message_ids = await _collect_day_message_ids(state)
    if extra_message_ids:
        day_message_ids.extend(extra_message_ids)

    old_norm_id = await get_norm_message_id(state)
    summary = await bot.send_message(chat_id=chat_id, text=summary_text)
    await set_norm_message_id(state, summary.message_id)
    if old_norm_id is not None and old_norm_id != summary.message_id:
        await _delete_message_ids(bot, chat_id, [old_norm_id], state)

    db_user = await _load_registered_user(telegram_id)
    if db_user is None:
        await _delete_message_ids(bot, chat_id, day_message_ids, state)
        await set_day_entry_message_ids(state, [])
        await clear_state_keep_ui(state, keep_day_entry=False)
        await bot.send_message(chat_id, "Сначала /start и регистрация.")
        return

    await sync_header_ids_from_user(state, db_user)
    if (
        new_kcal is not None
        and new_proteins is not None
        and new_fats is not None
        and new_carbs is not None
    ):
        has_habits = bool(db_user.has_bad_habits) if db_user.has_bad_habits is not None else False
        await edit_header_targets_message(
            bot,
            chat_id,
            state,
            db_user,
            build_target_kcal_message(
                target_kcal=new_kcal,
                proteins_g=new_proteins,
                fats_g=new_fats,
                carbs_g=new_carbs,
                has_bad_habits=has_habits,
            ),
        )

    await publish_cabinet_card(
        bot,
        chat_id,
        state,
        db_user,
        _days_since_registration(db_user.created_at),
        also_delete_message_ids=day_message_ids,
    )
    await set_day_entry_message_ids(state, [])
    await clear_state_keep_ui(state, keep_day_entry=False)


@beartype
async def _publish_cabinet_from_message(message: Message, state: FSMContext) -> None:
    """Показать ЛК после текстового шага (смена нормы)."""
    bot = message.bot
    from_user = message.from_user
    if bot is None or from_user is None:
        await clear_state_keep_ui(state)
        return
    day_message_ids = await _collect_day_message_ids(state)
    if message.message_id not in day_message_ids:
        day_message_ids.append(message.message_id)
    db_user = await _load_registered_user(from_user.id)
    if db_user is None:
        await _delete_message_ids(bot, message.chat.id, day_message_ids, state)
        await clear_state_keep_ui(state)
        await bot.send_message(message.chat.id, "Сначала /start и регистрация.")
        return
    await publish_cabinet_card(
        bot,
        message.chat.id,
        state,
        db_user,
        _days_since_registration(db_user.created_at),
        also_delete_message_ids=day_message_ids,
    )
    await set_day_entry_message_ids(state, [])
    await clear_state_keep_ui(state, keep_day_entry=False)


@router.callback_query(StateFilter(DayEntryStates.waiting_edit_data_menu), EditDataCb.filter())
@beartype
async def process_edit_data_choice(
    callback: CallbackQuery,
    callback_data: EditDataCb,
    state: FSMContext,
) -> None:
    """Подменю: смена основного обмена или заглушка личных данных."""
    msg = _callback_message(callback)
    data = await state.get_data()
    offset_raw = data.get(_UTC_OFFSET_KEY)
    db_user = await _load_registered_user(callback.from_user.id)
    offset = (
        offset_raw
        if isinstance(offset_raw, int) and not isinstance(offset_raw, bool)
        else (
            db_user.utc_offset_minutes
            if db_user is not None and db_user.utc_offset_minutes is not None
            else MOSCOW_UTC_OFFSET_MINUTES
        )
    )

    if callback_data.action == "profile":
        await callback.answer()
        if msg is not None:
            await _track_day_message(state, msg.message_id)
            await _delete_prompt_message(msg)
        if msg is not None and msg.bot is not None:
            await publish_context_message(
                msg.bot,
                msg.chat.id,
                state,
                "Раздел «Изменить личные данные» пока в разработке. Скоро здесь появится функционал.",
            )
            await set_day_entry_message_ids(state, [])
            await clear_state_keep_ui(state, keep_day_entry=False)
        return

    if callback_data.action != "target":
        await callback.answer("Неизвестный выбор.", show_alert=True)
        return

    await callback.answer()
    if msg is not None:
        await _track_day_message(state, msg.message_id)
        await _delete_prompt_message(msg)
    if msg is None or msg.bot is None:
        return
    await begin_target_change(
        bot=msg.bot,
        chat_id=msg.chat.id,
        telegram_id=callback.from_user.id,
        state=state,
        offset_minutes=offset,
    )


@router.callback_query(StateFilter(DayEntryStates.waiting_quick_dates), DayQuickDateCb.filter())
@beartype
async def process_quick_date(
    callback: CallbackQuery,
    callback_data: DayQuickDateCb,
    state: FSMContext,
) -> None:
    """Обработать быструю дату (0…4) или конструктор другой даты (−1)."""
    data = await state.get_data()
    raw_offset = data.get(_UTC_OFFSET_KEY)
    if not isinstance(raw_offset, int) or isinstance(raw_offset, bool):
        db_user = await _load_registered_user(callback.from_user.id)
        if db_user is None or db_user.utc_offset_minutes is None:
            await callback.answer(
                "Сначала выберите часовой пояс (/add_date или /reset).",
                show_alert=True,
            )
            await clear_state_keep_ui(state)
            return
        raw_offset = db_user.utc_offset_minutes
        await state.update_data({_UTC_OFFSET_KEY: raw_offset})

    offset = raw_offset
    msg = _callback_message(callback)
    day_offset = callback_data.day_offset

    if day_offset == -1:
        await state.set_state(DayEntryStates.waiting_custom_year)
        await callback.answer()
        if msg is not None:
            await _track_day_message(state, msg.message_id)
            await _answer_tracked(
                msg,
                state,
                f"{custom_date_progress(None, None)}\nВыберите год:",
                reply_markup=year_inline_keyboard(_custom_years(offset)),
            )
            await _delete_prompt_message(msg)
        return

    if day_offset < 0 or day_offset > 4:
        await callback.answer("Неизвестный вариант.", show_alert=True)
        return

    chosen = local_today(offset) - timedelta(days=day_offset)
    await _finish_date_selection(
        callback=callback,
        state=state,
        offset_minutes=offset,
        chosen=chosen,
    )


@router.message(StateFilter(DayEntryStates.waiting_target_reason), F.text)
@beartype
async def process_target_reason(message: Message, state: FSMContext) -> None:
    """Принять причину смены нормы и спросить ккал."""
    await _track_day_message(state, message.message_id)
    if message.text is None:
        await _answer_tracked(message, state, _TARGET_REASON_HELP)
        return
    reason = parse_change_reason(message.text)
    if reason is None:
        await _answer_tracked(
            message,
            state,
            "Причина слишком короткая или длинная. Напишите от 5 символов.",
        )
        return
    await state.update_data({_TARGET_REASON_KEY: reason})
    await state.set_state(DayEntryStates.waiting_target_kcal)
    await _answer_tracked(message, state, _TARGET_KCAL_HELP)


@router.message(StateFilter(DayEntryStates.waiting_target_kcal), F.text)
@beartype
async def process_target_kcal(message: Message, state: FSMContext) -> None:
    """Принять целевые ккал и спросить белок."""
    await _track_day_message(state, message.message_id)
    if message.text is None:
        await _answer_tracked(message, state, _TARGET_KCAL_HELP)
        return
    kcal = parse_target_kcal(message.text)
    if kcal is None:
        await _answer_tracked(message, state, "Введите калорийность целым числом.")
        return
    await state.update_data({_TARGET_KCAL_KEY: kcal})
    await state.set_state(DayEntryStates.waiting_target_protein)
    await _answer_tracked(message, state, _TARGET_PROTEIN_HELP)


@router.message(StateFilter(DayEntryStates.waiting_target_protein), F.text)
@beartype
async def process_target_protein(message: Message, state: FSMContext) -> None:
    """Принять белок и спросить жир."""
    await _track_day_message(state, message.message_id)
    if message.text is None:
        await _answer_tracked(message, state, _TARGET_PROTEIN_HELP)
        return
    proteins = parse_macro_grams(message.text)
    if proteins is None:
        await _answer_tracked(message, state, "Введите белок целым числом от 1 до 999 г.")
        return
    await state.update_data({_TARGET_PROTEIN_KEY: proteins})
    await state.set_state(DayEntryStates.waiting_target_fat)
    await _answer_tracked(message, state, _TARGET_FAT_HELP)


@router.message(StateFilter(DayEntryStates.waiting_target_fat), F.text)
@beartype
async def process_target_fat(message: Message, state: FSMContext) -> None:
    """Принять жир, посчитать углеводы, сохранить норму и вернуть в ЛК."""
    await _track_day_message(state, message.message_id)
    if message.text is None:
        await _answer_tracked(message, state, _TARGET_FAT_HELP)
        return
    fats = parse_macro_grams(message.text)
    if fats is None:
        await _answer_tracked(message, state, "Введите жир целым числом от 1 до 999 г.")
        return

    data = await state.get_data()
    reason = data.get(_TARGET_REASON_KEY)
    kcal_raw = data.get(_TARGET_KCAL_KEY)
    protein_raw = data.get(_TARGET_PROTEIN_KEY)
    if (
        not isinstance(reason, str)
        or not isinstance(kcal_raw, int)
        or isinstance(kcal_raw, bool)
        or not isinstance(protein_raw, int)
        or isinstance(protein_raw, bool)
    ):
        await _answer_tracked(
            message,
            state,
            "Сессия сбилась. Нажмите «Сделать запись» в ЛК ещё раз.",
        )
        await clear_state_keep_ui(state)
        return

    carbs = calc_carbs_from_kcal_pf(kcal=kcal_raw, proteins_g=protein_raw, fats_g=fats)
    if carbs is None:
        await _answer_tracked(
            message,
            state,
            "Не удалось посчитать углеводы (1–999 г) из ваших ккал, белка и жира.\n"
            "Уменьшите белок/жир или увеличьте калорийность и попробуйте снова.",
        )
        return

    telegram_user = message.from_user
    if telegram_user is None:
        await _answer_tracked(message, state, "Не удалось определить пользователя.")
        return

    session_factory = get_session_factory()
    saved = None
    remaining = 0
    try:
        async with session_factory() as session:
            offset_raw = data.get(_UTC_OFFSET_KEY)
            offset = (
                offset_raw
                if isinstance(offset_raw, int) and not isinstance(offset_raw, bool)
                else MOSCOW_UTC_OFFSET_MINUTES
            )
            db_user = await get_user_by_telegram_id(session, telegram_user.id)
            if db_user is None:
                await _answer_tracked(message, state, "Сначала /start и регистрация.")
                await clear_state_keep_ui(state)
                return
            month_start, month_end = local_month_bounds(offset)
            used = await count_target_changes_in_month(
                session, db_user.id, month_start, month_end
            )
            if used >= target_change_limit():
                if message.bot is not None:
                    await _finish_target_change_ui(
                        bot=message.bot,
                        chat_id=message.chat.id,
                        telegram_id=telegram_user.id,
                        state=state,
                        summary_text=_TARGET_LIMIT_MSG,
                        extra_message_ids=[message.message_id],
                    )
                return
            saved = await apply_target_change(
                session,
                telegram_user.id,
                reason=reason,
                new_kcal=kcal_raw,
                new_proteins=protein_raw,
                new_fats=fats,
                new_carbs=carbs,
            )
            remaining = max(0, target_change_limit() - (used + 1))
    except Exception:
        logger.exception(
            "Не удалось сохранить смену нормы telegram_id=%s",
            telegram_user.id,
        )
        await _answer_tracked(
            message,
            state,
            "Не удалось сохранить норму. Попробуйте ещё раз позже.",
        )
        return

    if saved is None:
        await _answer_tracked(message, state, "Сначала /start и регистрация.")
        await clear_state_keep_ui(state)
        return

    if message.bot is None:
        await clear_state_keep_ui(state)
        return

    await _finish_target_change_ui(
        bot=message.bot,
        chat_id=message.chat.id,
        telegram_id=telegram_user.id,
        state=state,
        summary_text=_format_new_norm_summary(
            kcal=kcal_raw,
            proteins_g=protein_raw,
            fats_g=fats,
            carbs_g=carbs,
            remaining_changes=remaining,
        ),
        extra_message_ids=[message.message_id],
        new_kcal=kcal_raw,
        new_proteins=protein_raw,
        new_fats=fats,
        new_carbs=carbs,
    )


@router.callback_query(StateFilter(DayEntryStates.waiting_metric_choice), DayMetricCb.filter())
@beartype
async def process_metric_choice(
    callback: CallbackQuery,
    callback_data: DayMetricCb,
    state: FSMContext,
) -> None:
    """Перейти к вводу веса/БЖУ/тренировки или вернуться в личный кабинет."""
    msg = _callback_message(callback)

    if callback_data.action == "cabinet":
        await _return_to_cabinet(callback, state)
        return

    if callback_data.action == "weight":
        await state.set_state(DayEntryStates.waiting_weight)
        await callback.answer()
        if msg is not None:
            await _track_day_message(state, msg.message_id)
            await _answer_tracked(msg, state, _WEIGHT_HELP)
            await _delete_prompt_message(msg)
        return

    if callback_data.action == "macros":
        await state.set_state(DayEntryStates.waiting_macros)
        await callback.answer()
        if msg is not None:
            await _track_day_message(state, msg.message_id)
            await _answer_tracked(msg, state, _MACROS_HELP)
            await _delete_prompt_message(msg)
        return

    if callback_data.action == "gym":
        await state.set_state(DayEntryStates.waiting_gym)
        await callback.answer()
        if msg is not None:
            await _track_day_message(state, msg.message_id)
            await _answer_tracked(
                msg,
                state,
                "Была ли тренировка в этот день?",
                reply_markup=gym_choice_inline_keyboard(),
            )
            await _delete_prompt_message(msg)
        return

    await callback.answer("Неизвестный выбор.", show_alert=True)


@router.callback_query(StateFilter(DayEntryStates.waiting_gym), DayGymCb.filter())
@beartype
async def process_gym_choice(
    callback: CallbackQuery,
    callback_data: DayGymCb,
    state: FSMContext,
) -> None:
    """Сохранить отметку тренировки и снова предложить метрики."""
    msg = _callback_message(callback)
    session_data = await _read_entry_session(state)
    if session_data is None:
        await callback.answer("Сессия сбилась. Нажмите «Сделать запись» в ЛК.", show_alert=True)
        await clear_state_keep_ui(state)
        return

    chosen, offset_minutes = session_data
    gym_value = callback_data.was == 1
    day_start, day_end = local_day_bounds(chosen, offset_minutes)
    entry_dt = _entry_datetime(chosen, offset_minutes)

    session_factory = get_session_factory()
    try:
        async with session_factory() as session:
            db_user = await get_user_by_telegram_id(session, callback.from_user.id)
            if db_user is None:
                await callback.answer("Сначала /start и регистрация.", show_alert=True)
                await clear_state_keep_ui(state)
                return
            await upsert_daily_entry(
                session,
                db_user.id,
                day_start,
                day_end,
                entry_dt,
                gym=gym_value,
                set_gym=True,
            )
    except Exception:
        logger.exception(
            "Не удалось сохранить тренировку telegram_id=%s date=%s",
            callback.from_user.id,
            chosen.isoformat(),
        )
        await callback.answer("Не удалось сохранить. Попробуйте позже.", show_alert=True)
        return

    await callback.answer()
    if msg is not None:
        await _track_day_message(state, msg.message_id)
        gym_label = "была" if gym_value else "не было"
        await _answer_tracked(
            msg,
            state,
            f"Тренировка за {format_date_ru(chosen)}: {gym_label}.",
        )
        await _delete_prompt_message(msg)
        await _offer_metric_choice_again(msg, state, chosen)


@router.message(StateFilter(DayEntryStates.waiting_weight), F.text)
@beartype
async def process_weight_only(message: Message, state: FSMContext) -> None:
    """Принять вес (float) и обновить единственную запись на выбранную дату."""
    await _track_day_message(state, message.message_id)

    if message.text is None:
        await _answer_tracked(message, state, _WEIGHT_ERROR)
        return
    if message.text.startswith("/"):
        await _answer_tracked(
            message,
            state,
            "Сейчас жду вес. Чтобы сменить дату — /add_date или ЛК.\n\n" + _WEIGHT_ERROR,
        )
        return

    weight = parse_weight_kg(message.text)
    if weight is None:
        await _answer_tracked(message, state, _WEIGHT_ERROR)
        return

    session_data = await _read_entry_session(state)
    if session_data is None:
        await _answer_tracked(
            message,
            state,
            "Сессия сбилась. Нажмите «Сделать запись» в ЛК или /add_date.",
        )
        await clear_state_keep_ui(state)
        return

    chosen, offset_minutes = session_data
    telegram_user = message.from_user
    if telegram_user is None:
        await _answer_tracked(message, state, "Не удалось определить пользователя.")
        return

    entry_dt = _entry_datetime(chosen, offset_minutes)
    day_start, day_end = local_day_bounds(chosen, offset_minutes)
    session_factory = get_session_factory()
    try:
        async with session_factory() as session:
            db_user = await get_user_by_telegram_id(session, telegram_user.id)
            if db_user is None:
                await _answer_tracked(message, state, "Сначала /start и регистрация.")
                await clear_state_keep_ui(state)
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
        await _answer_tracked(
            message,
            state,
            "Не удалось сохранить. Проверьте число и попробуйте ещё раз.",
        )
        return

    logger.info(
        "Вес сохранён entry_id=%s user_id=%s date=%s weight=%s",
        entry.id,
        entry.user_id,
        chosen.isoformat(),
        weight,
    )
    await _answer_tracked(
        message,
        state,
        f"Вес {weight} кг за {format_date_ru(chosen)} сохранён.",
    )
    await _offer_metric_choice_again(message, state, chosen)


@router.message(StateFilter(DayEntryStates.waiting_macros), F.text)
@beartype
async def process_macros_only(message: Message, state: FSMContext) -> None:
    """Принять БЖУ и обновить единственную запись на выбранную дату."""
    await _track_day_message(state, message.message_id)

    if message.text is None:
        await _answer_tracked(message, state, _MACROS_ERROR)
        return
    if message.text.startswith("/"):
        await _answer_tracked(
            message,
            state,
            "Сейчас жду БЖУ. Чтобы сменить дату — /add_date или ЛК.\n\n" + _MACROS_ERROR,
        )
        return

    parsed = parse_macros_line(message.text)
    if parsed is None:
        await _answer_tracked(message, state, _MACROS_ERROR)
        return

    session_data = await _read_entry_session(state)
    if session_data is None:
        await _answer_tracked(
            message,
            state,
            "Сессия сбилась. Нажмите «Сделать запись» в ЛК или /add_date.",
        )
        await clear_state_keep_ui(state)
        return

    chosen, offset_minutes = session_data
    telegram_user = message.from_user
    if telegram_user is None:
        await _answer_tracked(message, state, "Не удалось определить пользователя.")
        return

    entry_dt = _entry_datetime(chosen, offset_minutes)
    day_start, day_end = local_day_bounds(chosen, offset_minutes)
    session_factory = get_session_factory()
    comparison_block: str | None = None
    try:
        async with session_factory() as session:
            db_user = await get_user_by_telegram_id(session, telegram_user.id)
            if db_user is None:
                await _answer_tracked(message, state, "Сначала /start и регистрация.")
                await clear_state_keep_ui(state)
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
            targets = targets_from_user(db_user)
            if targets is not None:
                comparison_block = format_norm_comparison_block(
                    actual_kcal=entry.kkals,
                    actual_proteins=entry.proteins,
                    actual_fats=entry.fats,
                    actual_carbs=entry.carbs,
                    targets=targets,
                )
    except Exception:
        logger.exception(
            "Не удалось сохранить БЖУ telegram_id=%s date=%s",
            telegram_user.id,
            chosen.isoformat(),
        )
        await _answer_tracked(
            message,
            state,
            "Не удалось сохранить. Проверьте числа и попробуйте ещё раз.",
        )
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
    reply = (
        f"БЖУ за {format_date_ru(chosen)}: "
        f"{parsed.proteins}/{parsed.fats}/{parsed.carbs} · ккал {kkals_text}."
    )
    if comparison_block is not None:
        reply = f"{reply}\n\n{comparison_block}"
    await _answer_tracked(message, state, reply)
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
        await clear_state_keep_ui(state)
        return

    await state.update_data({_UTC_OFFSET_KEY: offset})
    await callback.answer()
    msg = _callback_message(callback)
    if msg is None or msg.bot is None:
        logger.error("Нет сообщения/bot после выбора TZ telegram_id=%s", telegram_id)
        return

    await _track_day_message(state, msg.message_id)
    await _answer_tracked(
        msg,
        state,
        f"Часовой пояс сохранён: {format_utc_offset(offset)}.",
    )
    await _delete_prompt_message(msg)
    await _send_quick_dates(
        bot=msg.bot,
        chat_id=msg.chat.id,
        state=state,
        db_user=updated,
        offset_minutes=offset,
    )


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
        await clear_state_keep_ui(state)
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
        await _track_day_message(state, msg.message_id)
        await _answer_tracked(
            msg,
            state,
            f"{custom_date_progress(callback_data.year, None)}\nВыберите месяц:",
            reply_markup=month_inline_keyboard(),
        )
        await _delete_prompt_message(msg)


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
        await clear_state_keep_ui(state)
        return

    await state.update_data({_CUSTOM_MONTH_KEY: callback_data.month})
    await state.set_state(DayEntryStates.waiting_custom_day)
    await callback.answer()
    msg = _callback_message(callback)
    if msg is not None:
        await _track_day_message(state, msg.message_id)
        await _answer_tracked(
            msg,
            state,
            f"{custom_date_progress(raw_year, callback_data.month)}\nВыберите день:",
            reply_markup=day_inline_keyboard(raw_year, callback_data.month),
        )
        await _delete_prompt_message(msg)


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
        await clear_state_keep_ui(state)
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
    if current == DayEntryStates.waiting_quick_dates.state:
        await message.answer("Выберите день кнопкой или «другую запись».")
        return
    if current == DayEntryStates.waiting_edit_data_menu.state:
        await message.answer("Выберите кнопкой, что изменить.")
        return
    if current in {
        DayEntryStates.waiting_custom_year.state,
        DayEntryStates.waiting_custom_month.state,
        DayEntryStates.waiting_custom_day.state,
    }:
        await message.answer("Продолжите выбор даты кнопками (год → месяц → день).")
        return
    if current == DayEntryStates.waiting_metric_choice.state:
        await message.answer("Выберите кнопкой: Вес, Б Ж У, Тренировка или «В личный кабинет».")
        return
    if current == DayEntryStates.waiting_weight.state:
        await message.answer(_WEIGHT_ERROR)
        return
    if current == DayEntryStates.waiting_macros.state:
        await message.answer(_MACROS_ERROR)
        return
    if current == DayEntryStates.waiting_gym.state:
        await message.answer("Отметьте тренировку кнопкой: «Была» или «Не было».")
        return
    if current == DayEntryStates.waiting_target_reason.state:
        await message.answer(_TARGET_REASON_HELP)
        return
    if current == DayEntryStates.waiting_target_kcal.state:
        await message.answer("Введите калорийность целым числом.")
        return
    if current == DayEntryStates.waiting_target_protein.state:
        await message.answer("Введите белок целым числом от 1 до 999 г.")
        return
    if current == DayEntryStates.waiting_target_fat.state:
        await message.answer("Введите жир целым числом от 1 до 999 г.")
        return
    await message.answer("Нажмите «Сделать запись» в ЛК или /add_date.")

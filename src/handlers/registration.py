from __future__ import annotations

import logging

from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandStart, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardMarkup,
    Message,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
)
from beartype import beartype

from src.admin import is_admin_telegram_id
from src.db.enums import GOAL_LABELS, LIFESTYLE_LABELS, SEX_LABELS, Goal, Lifestyle, Sex
from src.db.repository import (
    complete_user_phase2,
    create_user_phase1,
    delete_user_by_telegram_id,
    get_registration_progress,
    get_user_by_telegram_id,
    is_registration_complete,
    save_header_message_ids,
)
from src.db.session import get_session_factory
from src.keyboards.main_menu import main_menu_keyboard
from src.keyboards.registration import (
    REGISTER_BUTTON_TEXT,
    RegBadHabitsCb,
    RegEditCb,
    RegGoalCb,
    RegLifestyleCb,
    RegSexCb,
    bad_habits_inline_keyboard,
    edit_fields_inline_keyboard,
    goal_inline_keyboard,
    greeting_edit_inline_keyboard,
    lifestyle_inline_keyboard,
    register_reply_keyboard,
    sex_inline_keyboard,
)
from src.nutrition.calorie_target import calc_nutrition_targets
from src.nutrition.header_text import build_target_kcal_message
from src.parsing.registration import parse_age, parse_height, parse_name, parse_weight
from src.timezones import (
    MOSCOW_UTC_OFFSET_MINUTES,
    format_date_ru,
    timezone_from_offset,
)
from src.ui.context_messages import (
    HEADER_PROFILE_MSG_ID_KEY,
    HEADER_TARGETS_MSG_ID_KEY,
    clear_state_keep_ui,
    restore_ui_message_ids,
    set_header_message_ids,
    sync_header_ids_from_user,
)

logger = logging.getLogger(__name__)

router = Router(name="registration")

_REG_MSG_IDS_KEY = "reg_message_ids"
_EDIT_RETURN_KEY = "edit_return_state"
_PHASE1_GREETING_ID_KEY = "phase1_greeting_message_id"
_SUPPORT_HINT = (
    "❗ Если вы заметите ошибку в данных позже, напишите нам "
    "(Меню → Поддержка) ❗\n\n"
)
_PHASE2_INTRO = (
    "Цель, которую вы определили для себя, более чем выполнима!\n"
    "Пожалуйста, расскажите нам о себе чуть больше,\n"
    "ещё 3 кратких вопроса"
)
_WEIGHT_PROMPT = "Каков ваш вес на текущий момент?"
_HEIGHT_PROMPT = "Введите ваш рост в сантиметрах"
_HABITS_PROMPT = (
    "У вас есть вредные привычки? "
    "(Речь о курении и алкоголе, частых срывах питания, проблемах со сном)"
)


class RegistrationStates(StatesGroup):
    """Шаги диалога регистрации (две фазы)."""

    waiting_name = State()
    waiting_sex = State()
    waiting_age = State()
    waiting_lifestyle = State()
    waiting_goal = State()
    waiting_weight = State()
    waiting_height = State()
    waiting_bad_habits = State()


@beartype
def _callback_message(callback: CallbackQuery) -> Message | None:
    """Вернуть Message из callback, если сообщение ещё доступно."""
    if isinstance(callback.message, Message):
        return callback.message
    return None


@beartype
async def _track_message(state: FSMContext, message_id: int) -> None:
    """Запомнить id сообщения, чтобы удалить его после шага регистрации."""
    data = await state.get_data()
    raw_ids = data.get(_REG_MSG_IDS_KEY, [])
    ids: list[int] = [item for item in raw_ids if isinstance(item, int)] if isinstance(raw_ids, list) else []
    if message_id not in ids:
        ids.append(message_id)
    await state.update_data({_REG_MSG_IDS_KEY: ids})


@beartype
async def _answer_and_track(
    message: Message,
    state: FSMContext,
    text: str,
    *,
    reply_markup: InlineKeyboardMarkup | ReplyKeyboardMarkup | ReplyKeyboardRemove | None = None,
) -> Message:
    """Ответить пользователю и сохранить id ответа бота для очистки чата."""
    sent = await message.answer(text, reply_markup=reply_markup)
    await _track_message(state, sent.message_id)
    return sent


@beartype
def _editable_fields_from_data(data: dict[str, object]) -> list[str]:
    """Поля, которые уже есть в FSM и можно исправить."""
    fields: list[str] = []
    if isinstance(data.get("sex"), str):
        fields.append("sex")
    if isinstance(data.get("name"), str):
        fields.append("name")
    age = data.get("age")
    if isinstance(age, int) and not isinstance(age, bool):
        fields.append("age")
    if isinstance(data.get("lifestyle"), str):
        fields.append("lifestyle")
    if isinstance(data.get("goal"), str):
        fields.append("goal")
    weight = data.get("weight_kg")
    if isinstance(weight, (int, float)) and not isinstance(weight, bool):
        fields.append("weight")
    height = data.get("height_cm")
    if isinstance(height, int) and not isinstance(height, bool):
        fields.append("height")
    if isinstance(data.get("has_bad_habits"), bool):
        fields.append("bad_habits")
    return fields


@beartype
def _build_phase1_summary(
    *,
    name: str,
    age: int,
    sex: Sex,
    lifestyle: Lifestyle,
    goal: Goal,
    is_admin: bool,
) -> str:
    """Карточка после 1-й фазы (без веса/роста)."""
    summary = (
        "Регистрация завершена!\n\n"
        f"👤 Имя: {name}\n"
        f"🚻 Пол: {SEX_LABELS[sex]}\n"
        f"🎂 Возраст: {age}\n"
        f"🚶 Образ жизни: {LIFESTYLE_LABELS[lifestyle]}\n"
        f"🎯 Цель: {GOAL_LABELS[goal]}"
    )
    if is_admin:
        summary += "\n🛡 Роль: администратор"
    return summary


@beartype
def _build_full_summary(
    *,
    registered_on: str,
    name: str,
    lifestyle: Lifestyle,
    goal: Goal,
    weight_kg: float,
    height_cm: int,
    is_admin: bool,
) -> str:
    """Финальная карточка профиля после полной регистрации."""
    summary = (
        f"👤 Имя: {name}\n"
        f"🚶 Образ жизни: {LIFESTYLE_LABELS[lifestyle]}\n"
        f"🎯 Цель: {GOAL_LABELS[goal]}\n"
        f"⚖️ Вес: {weight_kg} кг\n"
        f"📏 Рост: {height_cm} см"
    )
    if is_admin:
        summary += "\n🛡 Роль: администратор"
    summary += f"\nДата ({registered_on})"
    return summary


@beartype
def _format_registration_date(created_at: object, utc_offset_minutes: int | None) -> str:
    """Дата регистрации в поясе пользователя (ДД.ММ.ГГГГ)."""
    from datetime import datetime, timezone

    offset = (
        utc_offset_minutes
        if isinstance(utc_offset_minutes, int) and not isinstance(utc_offset_minutes, bool)
        else MOSCOW_UTC_OFFSET_MINUTES
    )
    if not isinstance(created_at, datetime):
        return format_date_ru(datetime.now(tz=timezone_from_offset(offset)).date())
    aware = created_at if created_at.tzinfo is not None else created_at.replace(tzinfo=timezone.utc)
    local_day = aware.astimezone(timezone_from_offset(offset)).date()
    return format_date_ru(local_day)


@beartype
async def _delete_message_id_list(bot: Bot, chat_id: int, message_ids: list[int]) -> None:
    """Удалить список сообщений пакетами (best effort)."""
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
                "Пакетное удаление не удалось chat_id=%s, пробуем по одному (%s шт.)",
                chat_id,
                len(chunk),
            )
            for message_id in chunk:
                try:
                    await bot.delete_message(chat_id=chat_id, message_id=message_id)
                except Exception:
                    logger.debug(
                        "Не удалось удалить message_id=%s chat_id=%s",
                        message_id,
                        chat_id,
                    )


@beartype
async def _cleanup_chat_except(
    bot: Bot,
    chat_id: int,
    state: FSMContext,
    keep_message_id: int,
) -> None:
    """Удалить историю регистрации, оставив одно сообщение."""
    data = await state.get_data()
    raw_ids = data.get(_REG_MSG_IDS_KEY, [])
    tracked: list[int] = (
        [item for item in raw_ids if isinstance(item, int)] if isinstance(raw_ids, list) else []
    )
    to_delete: set[int] = set()
    low = min(tracked) if tracked else keep_message_id
    start_id = max(1, min(low, keep_message_id) - 150)
    for message_id in range(start_id, keep_message_id):
        to_delete.add(message_id)
    high = max(tracked) if tracked else keep_message_id
    for message_id in range(keep_message_id + 1, high + 1):
        to_delete.add(message_id)
    for message_id in tracked:
        if message_id != keep_message_id:
            to_delete.add(message_id)
    await _delete_message_id_list(bot, chat_id, list(to_delete))
    await state.update_data({_REG_MSG_IDS_KEY: [keep_message_id]})


@beartype
async def _cleanup_all_tracked(
    bot: Bot,
    chat_id: int,
    state: FSMContext,
    *,
    extra_message_ids: list[int] | None = None,
) -> None:
    """Удалить все отслеживаемые сообщения регистрации (включая диапазон выше)."""
    data = await state.get_data()
    raw_ids = data.get(_REG_MSG_IDS_KEY, [])
    tracked: list[int] = (
        [item for item in raw_ids if isinstance(item, int)] if isinstance(raw_ids, list) else []
    )
    if extra_message_ids:
        tracked.extend(extra_message_ids)
    if not tracked:
        return
    low = min(tracked)
    high = max(tracked)
    start_id = max(1, low - 150)
    to_delete = list(range(start_id, high + 1))
    await _delete_message_id_list(bot, chat_id, to_delete)
    await state.update_data({_REG_MSG_IDS_KEY: []})


@beartype
async def _load_fsm_from_partial_user(state: FSMContext, telegram_id: int) -> bool:
    """Заполнить FSM из БД для пользователя, завершившего только фазу 1."""
    session_factory = get_session_factory()
    async with session_factory() as session:
        user = await get_user_by_telegram_id(session, telegram_id)
        if user is None:
            return False
        progress = await get_registration_progress(session, user.id)
        if progress is None or not progress.finish_1st or progress.finish_2nd:
            return False
        await state.update_data(
            telegram_id=telegram_id,
            name=user.name,
            age=user.age,
            sex=user.sex,
            lifestyle=user.lifestyle,
            goal=user.goal,
        )
        return True


@beartype
async def _ask_weight(message: Message, state: FSMContext) -> None:
    """Перейти к вопросу о весе (фаза 2)."""
    await state.set_state(RegistrationStates.waiting_weight)
    await _answer_and_track(message, state, _WEIGHT_PROMPT)


@beartype
async def _resume_after_edit(message: Message, state: FSMContext, return_state: str) -> None:
    """Вернуть к шагу регистрации после правки поля."""
    await state.update_data({_EDIT_RETURN_KEY: None})

    if return_state == RegistrationStates.waiting_sex.state:
        await state.set_state(RegistrationStates.waiting_sex)
        await _answer_and_track(
            message,
            state,
            "Продолжите регистрацию — укажите пол:",
            reply_markup=sex_inline_keyboard(),
        )
        return
    if return_state == RegistrationStates.waiting_name.state:
        await state.set_state(RegistrationStates.waiting_name)
        await _answer_and_track(message, state, "Продолжите регистрацию — напишите имя:")
        return
    if return_state == RegistrationStates.waiting_age.state:
        await state.set_state(RegistrationStates.waiting_age)
        await _answer_and_track(message, state, "Продолжите регистрацию — напишите возраст:")
        return
    if return_state == RegistrationStates.waiting_lifestyle.state:
        await state.set_state(RegistrationStates.waiting_lifestyle)
        await _answer_and_track(
            message,
            state,
            "Продолжите регистрацию — насколько вы активный человек?",
            reply_markup=lifestyle_inline_keyboard(with_edit=True),
        )
        return
    if return_state == RegistrationStates.waiting_goal.state:
        await state.set_state(RegistrationStates.waiting_goal)
        await _answer_and_track(
            message,
            state,
            "Продолжите регистрацию — какую цель вы бы предложили для себя?",
            reply_markup=goal_inline_keyboard(with_edit=True),
        )
        return
    if return_state == RegistrationStates.waiting_weight.state:
        await state.set_state(RegistrationStates.waiting_weight)
        await _answer_and_track(
            message,
            state,
            "Продолжите регистрацию — каков ваш вес?",
        )
        return
    if return_state == RegistrationStates.waiting_height.state:
        await state.set_state(RegistrationStates.waiting_height)
        await _answer_and_track(
            message,
            state,
            "Продолжите регистрацию — введите рост в сантиметрах:",
            reply_markup=greeting_edit_inline_keyboard(),
        )
        return
    if return_state == RegistrationStates.waiting_bad_habits.state:
        await state.set_state(RegistrationStates.waiting_bad_habits)
        await _answer_and_track(
            message,
            state,
            "Продолжите регистрацию — ответьте про вредные привычки:",
            reply_markup=bad_habits_inline_keyboard(with_edit=True),
        )
        return

    await state.set_state(RegistrationStates.waiting_lifestyle)
    await _answer_and_track(
        message,
        state,
        "Продолжите регистрацию — насколько вы активный человек?",
        reply_markup=lifestyle_inline_keyboard(with_edit=True),
    )


@beartype
async def _try_resume_after_edit(message: Message, state: FSMContext) -> bool:
    """Если шла правка поля — вернуться к прежнему шагу. True = правка завершена."""
    data = await state.get_data()
    return_raw = data.get(_EDIT_RETURN_KEY)
    if isinstance(return_raw, str) and return_raw:
        await _resume_after_edit(message, state, return_raw)
        return True
    return False


@beartype
async def _finish_phase1(
    message: Message,
    state: FSMContext,
    *,
    telegram_id: int,
) -> None:
    """Сохранить фазу 1, показать приветствие, очистить чат, спросить фазу 2."""
    data = await state.get_data()
    name = data.get("name")
    age = data.get("age")
    sex_raw = data.get("sex")
    lifestyle_raw = data.get("lifestyle")
    goal_raw = data.get("goal")
    if (
        not isinstance(name, str)
        or not isinstance(age, int)
        or isinstance(age, bool)
        or not isinstance(sex_raw, str)
        or not isinstance(lifestyle_raw, str)
        or not isinstance(goal_raw, str)
    ):
        await _answer_and_track(
            message,
            state,
            "Данные регистрации потеряны. Нажмите /start и начните заново.",
        )
        await state.clear()
        return

    try:
        sex = Sex(sex_raw)
        lifestyle = Lifestyle(lifestyle_raw)
        goal = Goal(goal_raw)
    except ValueError:
        await _answer_and_track(message, state, "Данные повреждены. Нажмите /start.")
        await state.clear()
        return

    if message.bot is None:
        await state.clear()
        return

    session_factory = get_session_factory()
    try:
        async with session_factory() as session:
            existing = await get_user_by_telegram_id(session, telegram_id)
            if existing is not None:
                progress = await get_registration_progress(session, existing.id)
                if progress is not None and progress.finish_1st:
                    # Уже сохранили фазу 1 (повторный вызов) — идём дальше.
                    pass
                else:
                    await _answer_and_track(
                        message,
                        state,
                        f"Вы уже зарегистрированы как {existing.name}.",
                    )
                    await state.clear()
                    return
            else:
                await create_user_phase1(
                    session=session,
                    telegram_id=telegram_id,
                    name=name,
                    age=age,
                    sex=sex,
                    lifestyle=lifestyle,
                    goal=goal,
                    utc_offset_minutes=MOSCOW_UTC_OFFSET_MINUTES,
                )
    except Exception:
        logger.exception("Не удалось сохранить фазу 1 telegram_id=%s", telegram_id)
        await _answer_and_track(
            message,
            state,
            "Не удалось сохранить данные. Попробуйте /start ещё раз.",
        )
        return

    summary = _build_phase1_summary(
        name=name,
        age=age,
        sex=sex,
        lifestyle=lifestyle,
        goal=goal,
        is_admin=is_admin_telegram_id(telegram_id),
    )
    greeting = await message.answer(
        f"{_SUPPORT_HINT}{summary}",
        reply_markup=greeting_edit_inline_keyboard(),
    )
    await _track_message(state, greeting.message_id)
    await state.update_data({_PHASE1_GREETING_ID_KEY: greeting.message_id})

    await _cleanup_chat_except(message.bot, message.chat.id, state, greeting.message_id)

    # После очистки нельзя отвечать на удалённые сообщения — шлём в чат напрямую.
    await state.set_state(RegistrationStates.waiting_weight)
    intro = await message.bot.send_message(chat_id=message.chat.id, text=_PHASE2_INTRO)
    await _track_message(state, intro.message_id)
    weight_prompt = await message.bot.send_message(
        chat_id=message.chat.id,
        text=_WEIGHT_PROMPT,
    )
    await _track_message(state, weight_prompt.message_id)
    logger.info("Фаза 1 завершена telegram_id=%s", telegram_id)


@beartype
async def _finish_phase2(message: Message, state: FSMContext, *, telegram_id: int) -> None:
    """Сохранить фазу 2, очистить чат, показать итог + целевые ккал + меню."""
    data = await state.get_data()
    name = data.get("name")
    age = data.get("age")
    sex_raw = data.get("sex")
    lifestyle_raw = data.get("lifestyle")
    goal_raw = data.get("goal")
    weight_kg = data.get("weight_kg")
    height_cm = data.get("height_cm")
    has_bad_habits = data.get("has_bad_habits")

    if (
        not isinstance(name, str)
        or not isinstance(age, int)
        or isinstance(age, bool)
        or not isinstance(sex_raw, str)
        or not isinstance(lifestyle_raw, str)
        or not isinstance(goal_raw, str)
        or not isinstance(weight_kg, (int, float))
        or isinstance(weight_kg, bool)
        or not isinstance(height_cm, int)
        or isinstance(height_cm, bool)
        or not isinstance(has_bad_habits, bool)
    ):
        await _answer_and_track(
            message,
            state,
            "Данные регистрации потеряны. Нажмите /start и продолжите.",
        )
        await state.clear()
        return

    try:
        sex = Sex(sex_raw)
        lifestyle = Lifestyle(lifestyle_raw)
        goal = Goal(goal_raw)
    except ValueError:
        await _answer_and_track(message, state, "Данные повреждены. Нажмите /start.")
        await state.clear()
        return

    if message.bot is None:
        await state.clear()
        return

    weight_f = float(weight_kg)
    targets = calc_nutrition_targets(
        weight_kg=weight_f,
        height_cm=height_cm,
        age=age,
        sex=sex,
        lifestyle=lifestyle,
        goal=goal,
    )

    session_factory = get_session_factory()
    try:
        async with session_factory() as session:
            saved = await complete_user_phase2(
                session,
                telegram_id,
                name=name,
                age=age,
                sex=sex,
                lifestyle=lifestyle,
                goal=goal,
                weight_kg=weight_f,
                height_cm=height_cm,
                has_bad_habits=has_bad_habits,
                target_kcal=targets.target_kcal,
                target_proteins=targets.proteins_g,
                target_fats=targets.fats_g,
                target_carbs=targets.carbs_g,
            )
    except Exception:
        logger.exception("Не удалось сохранить фазу 2 telegram_id=%s", telegram_id)
        await _answer_and_track(
            message,
            state,
            "Не удалось сохранить данные. Попробуйте ещё раз или /start.",
        )
        return

    if saved is None:
        await _answer_and_track(
            message,
            state,
            "Профиль не найден. Нажмите /start и зарегистрируйтесь заново.",
        )
        await state.clear()
        return

    await _cleanup_all_tracked(
        message.bot,
        message.chat.id,
        state,
        extra_message_ids=[message.message_id],
    )

    full_summary = _build_full_summary(
        registered_on=_format_registration_date(saved.created_at, saved.utc_offset_minutes),
        name=name,
        lifestyle=lifestyle,
        goal=goal,
        weight_kg=weight_f,
        height_cm=height_cm,
        is_admin=saved.adm,
    )
    profile_msg = await message.bot.send_message(chat_id=message.chat.id, text=full_summary)
    targets_msg = await message.bot.send_message(
        chat_id=message.chat.id,
        text=build_target_kcal_message(
            target_kcal=targets.target_kcal,
            proteins_g=targets.proteins_g,
            fats_g=targets.fats_g,
            carbs_g=targets.carbs_g,
            has_bad_habits=has_bad_habits,
        ),
        reply_markup=main_menu_keyboard(),
    )
    try:
        async with session_factory() as session:
            await save_header_message_ids(
                session,
                telegram_id,
                profile_message_id=profile_msg.message_id,
                targets_message_id=targets_msg.message_id,
            )
    except Exception:
        logger.exception(
            "Не удалось сохранить id шапки telegram_id=%s",
            telegram_id,
        )
    await set_header_message_ids(
        state,
        profile_message_id=profile_msg.message_id,
        targets_message_id=targets_msg.message_id,
    )
    await clear_state_keep_ui(state, keep_day_entry=False)
    logger.info(
        "Регистрация полностью завершена: user_id=%s telegram_id=%s target_kcal=%s "
        "P=%s F=%s C=%s",
        saved.id,
        telegram_id,
        targets.target_kcal,
        targets.proteins_g,
        targets.fats_g,
        targets.carbs_g,
    )


@router.message(CommandStart())
@beartype
async def cmd_start(message: Message, state: FSMContext) -> None:
    """Приветствие, продолжение фазы 2 или кнопка регистрации."""
    snapshot = await state.get_data()
    await state.clear()
    await restore_ui_message_ids(
        state,
        {
            HEADER_PROFILE_MSG_ID_KEY: snapshot.get(HEADER_PROFILE_MSG_ID_KEY),
            HEADER_TARGETS_MSG_ID_KEY: snapshot.get(HEADER_TARGETS_MSG_ID_KEY),
        },
    )
    user = message.from_user
    if user is None:
        await message.answer("Не удалось определить пользователя.")
        return

    session_factory = get_session_factory()
    async with session_factory() as session:
        existing = await get_user_by_telegram_id(session, user.id)
        progress = (
            await get_registration_progress(session, existing.id) if existing is not None else None
        )
        complete = await is_registration_complete(session, user.id)

    if complete and existing is not None:
        await sync_header_ids_from_user(state, existing)
        welcome = f"С возвращением, {existing.name}! Вы уже зарегистрированы.\n\n"
        welcome += (
            "Чтобы выбрать день для записи питания и тренировок — "
            "команда «Добавить дату» (/add_date)."
        )
        if is_admin_telegram_id(user.id):
            welcome += "\nДля тестов: /reset — удалить профиль."
        await message.answer(welcome, reply_markup=main_menu_keyboard())
        return

    if existing is not None and progress is not None and progress.finish_1st and not progress.finish_2nd:
        await _load_fsm_from_partial_user(state, user.id)
        await _track_message(state, message.message_id)
        await _answer_and_track(message, state, _PHASE2_INTRO)
        await _ask_weight(message, state)
        return

    await _track_message(state, message.message_id)
    await _answer_and_track(
        message,
        state,
        "Привет! Начать очень просто — жми «Зарегистрироваться»",
        reply_markup=register_reply_keyboard(),
    )


@router.message(Command("reset"))
@beartype
async def cmd_reset(message: Message, state: FSMContext) -> None:
    """Удалить свой профиль из БД (только администратор)."""
    await state.clear()
    user = message.from_user
    if user is None:
        await message.answer("Не удалось определить пользователя.")
        return

    if not is_admin_telegram_id(user.id):
        await message.answer("Команда только для администратора.")
        return

    session_factory = get_session_factory()
    try:
        async with session_factory() as session:
            deleted = await delete_user_by_telegram_id(session, user.id)
    except Exception:
        logger.exception("Не удалось удалить профиль telegram_id=%s", user.id)
        await message.answer("Не удалось удалить профиль. Попробуйте ещё раз.")
        return

    if deleted:
        await message.answer(
            "Профиль удалён из базы (вместе с записями дневника).\n"
            "Нажмите /start, чтобы зарегистрироваться заново.",
            reply_markup=ReplyKeyboardRemove(),
        )
    else:
        await message.answer(
            "В базе нет вашего профиля. Нажмите /start для регистрации.",
            reply_markup=ReplyKeyboardRemove(),
        )


@router.message(F.text == REGISTER_BUTTON_TEXT)
@beartype
async def start_registration(message: Message, state: FSMContext) -> None:
    """Начать опрос: пол → имя → возраст → образ жизни → цель."""
    user = message.from_user
    if user is None:
        await message.answer("Не удалось определить пользователя.")
        return

    session_factory = get_session_factory()
    async with session_factory() as session:
        existing = await get_user_by_telegram_id(session, user.id)
        if existing is not None:
            progress = await get_registration_progress(session, existing.id)
            if progress is not None and progress.finish_2nd:
                text = f"Вы уже зарегистрированы как {existing.name}."
                if is_admin_telegram_id(user.id):
                    text += "\nДля тестов: /reset — удалить профиль."
                await message.answer(text, reply_markup=ReplyKeyboardRemove())
                return
            if progress is not None and progress.finish_1st and not progress.finish_2nd:
                await state.clear()
                await _load_fsm_from_partial_user(state, user.id)
                await _track_message(state, message.message_id)
                await _answer_and_track(message, state, _PHASE2_INTRO)
                await _ask_weight(message, state)
                return

    await _track_message(state, message.message_id)
    await state.set_state(RegistrationStates.waiting_sex)
    # Inline М/Ж сразу в том же сообщении (edit после ReplyKeyboardRemove кнопки не показывает)
    await _answer_and_track(
        message,
        state,
        "Отлично! Укажите пол:",
        reply_markup=sex_inline_keyboard(),
    )


@router.callback_query(StateFilter(RegistrationStates.waiting_sex), RegSexCb.filter())
@beartype
async def process_sex(callback: CallbackQuery, callback_data: RegSexCb, state: FSMContext) -> None:
    """Принять пол и спросить имя."""
    try:
        sex = Sex(callback_data.value)
    except ValueError:
        await callback.answer("Некорректный выбор.", show_alert=True)
        return

    await state.update_data(sex=sex.value)
    await callback.answer()
    msg = _callback_message(callback)
    if msg is not None:
        await _track_message(state, msg.message_id)
        await msg.edit_reply_markup(reply_markup=None)
        if await _try_resume_after_edit(msg, state):
            return
        await state.set_state(RegistrationStates.waiting_name)
        # Убрать reply-кнопку «Зарегистрироваться», если она ещё видна
        sent = await msg.answer("Как вас зовут?", reply_markup=ReplyKeyboardRemove())
        await _track_message(state, sent.message_id)
        return
    await state.set_state(RegistrationStates.waiting_name)


@router.message(StateFilter(RegistrationStates.waiting_name), F.text)
@beartype
async def process_name(message: Message, state: FSMContext) -> None:
    """Принять имя и спросить возраст."""
    if message.text is None:
        return
    await _track_message(state, message.message_id)
    name = parse_name(message.text)
    if name is None:
        await _answer_and_track(
            message,
            state,
            "Имя должно быть от 1 до 50 символов: буквы, пробел или дефис. Попробуйте ещё раз.",
        )
        return

    await state.update_data(name=name)
    if await _try_resume_after_edit(message, state):
        return
    await state.set_state(RegistrationStates.waiting_age)
    await _answer_and_track(message, state, "Каков ваш возраст?")


@router.message(StateFilter(RegistrationStates.waiting_age), F.text)
@beartype
async def process_age(message: Message, state: FSMContext) -> None:
    """Принять возраст и предложить образ жизни."""
    if message.text is None:
        return
    await _track_message(state, message.message_id)
    age = parse_age(message.text)
    if age is None:
        await _answer_and_track(message, state, "Введите возраст целым числом.")
        return

    await state.update_data(age=age)
    if await _try_resume_after_edit(message, state):
        return
    await state.set_state(RegistrationStates.waiting_lifestyle)
    await _answer_and_track(
        message,
        state,
        "Насколько вы активный человек?",
        reply_markup=lifestyle_inline_keyboard(with_edit=True),
    )


@router.callback_query(StateFilter(RegistrationStates.waiting_lifestyle), RegLifestyleCb.filter())
@beartype
async def process_lifestyle(
    callback: CallbackQuery,
    callback_data: RegLifestyleCb,
    state: FSMContext,
) -> None:
    """Принять образ жизни и предложить цель."""
    try:
        lifestyle = Lifestyle(callback_data.value)
    except ValueError:
        await callback.answer("Некорректный выбор.", show_alert=True)
        return

    await state.update_data(lifestyle=lifestyle.value)
    await callback.answer()
    msg = _callback_message(callback)
    if msg is not None:
        await _track_message(state, msg.message_id)
        await msg.edit_reply_markup(reply_markup=None)
        if await _try_resume_after_edit(msg, state):
            return
        await state.set_state(RegistrationStates.waiting_goal)
        sent = await msg.answer(
            "Какую цель вы бы предложили достичь именно для себя?",
            reply_markup=goal_inline_keyboard(with_edit=True),
        )
        await _track_message(state, sent.message_id)
        return
    await state.set_state(RegistrationStates.waiting_goal)


@router.callback_query(StateFilter(RegistrationStates.waiting_goal), RegGoalCb.filter())
@beartype
async def process_goal(
    callback: CallbackQuery,
    callback_data: RegGoalCb,
    state: FSMContext,
) -> None:
    """Принять цель и завершить фазу 1."""
    try:
        goal = Goal(callback_data.value)
    except ValueError:
        await callback.answer("Некорректный выбор.", show_alert=True)
        return

    await state.update_data(goal=goal.value)
    if callback.from_user is not None:
        await state.update_data(telegram_id=callback.from_user.id)
    await callback.answer()
    msg = _callback_message(callback)
    if msg is None:
        return
    await _track_message(state, msg.message_id)
    await msg.edit_reply_markup(reply_markup=None)
    if await _try_resume_after_edit(msg, state):
        return

    telegram_id = callback.from_user.id if callback.from_user is not None else 0
    if telegram_id == 0:
        await _answer_and_track(msg, state, "Не удалось определить пользователя.")
        await state.clear()
        return
    await _finish_phase1(msg, state, telegram_id=telegram_id)


@router.message(StateFilter(RegistrationStates.waiting_weight), F.text)
@beartype
async def process_weight(message: Message, state: FSMContext) -> None:
    """Принять вес и спросить рост."""
    if message.text is None:
        return
    await _track_message(state, message.message_id)
    weight_kg = parse_weight(message.text)
    if weight_kg is None:
        await _answer_and_track(
            message,
            state,
            "Введите вес от 40 до 140 кг (например: 70 или 70.5).",
        )
        return

    await state.update_data(weight_kg=weight_kg)
    if await _try_resume_after_edit(message, state):
        return
    await state.set_state(RegistrationStates.waiting_height)
    await _answer_and_track(
        message,
        state,
        _HEIGHT_PROMPT,
        reply_markup=greeting_edit_inline_keyboard(),
    )


@router.message(StateFilter(RegistrationStates.waiting_height), F.text)
@beartype
async def process_height(message: Message, state: FSMContext) -> None:
    """Принять рост и спросить про вредные привычки."""
    if message.text is None:
        return
    await _track_message(state, message.message_id)
    height_cm = parse_height(message.text)
    if height_cm is None:
        await _answer_and_track(
            message,
            state,
            "Введите рост от 140 до 220 см целым числом.",
        )
        return

    await state.update_data(height_cm=height_cm)
    if await _try_resume_after_edit(message, state):
        return
    await state.set_state(RegistrationStates.waiting_bad_habits)
    await _answer_and_track(
        message,
        state,
        _HABITS_PROMPT,
        reply_markup=bad_habits_inline_keyboard(with_edit=True),
    )


@router.callback_query(StateFilter(RegistrationStates.waiting_bad_habits), RegBadHabitsCb.filter())
@beartype
async def process_bad_habits(
    callback: CallbackQuery,
    callback_data: RegBadHabitsCb,
    state: FSMContext,
) -> None:
    """Принять ответ про привычки и завершить фазу 2."""
    if callback_data.value not in {"yes", "no"}:
        await callback.answer("Некорректный выбор.", show_alert=True)
        return

    has_bad_habits = callback_data.value == "yes"
    await state.update_data(has_bad_habits=has_bad_habits)
    if callback.from_user is not None:
        await state.update_data(telegram_id=callback.from_user.id)
    await callback.answer()
    msg = _callback_message(callback)
    if msg is None:
        return
    await _track_message(state, msg.message_id)
    await msg.edit_reply_markup(reply_markup=None)
    if await _try_resume_after_edit(msg, state):
        return

    telegram_id = callback.from_user.id if callback.from_user is not None else 0
    if telegram_id == 0:
        await _answer_and_track(msg, state, "Не удалось определить пользователя.")
        await state.clear()
        return
    await _finish_phase2(msg, state, telegram_id=telegram_id)


@router.callback_query(
    StateFilter(
        RegistrationStates.waiting_sex,
        RegistrationStates.waiting_age,
        RegistrationStates.waiting_lifestyle,
        RegistrationStates.waiting_goal,
        RegistrationStates.waiting_weight,
        RegistrationStates.waiting_height,
        RegistrationStates.waiting_bad_habits,
    ),
    RegEditCb.filter(),
)
@beartype
async def process_edit_menu(
    callback: CallbackQuery,
    callback_data: RegEditCb,
    state: FSMContext,
) -> None:
    """Открыть список полей, начать правку выбранного или вернуться назад."""
    msg = _callback_message(callback)
    data = await state.get_data()

    if callback_data.action == "open":
        fields = _editable_fields_from_data(data)
        if not fields:
            await callback.answer("Пока нечего менять.", show_alert=True)
            return
        await callback.answer()
        if msg is not None:
            await _track_message(state, msg.message_id)
            sent = await msg.answer(
                "Что изменить? Выберите пункт:",
                reply_markup=edit_fields_inline_keyboard(fields),
            )
            await _track_message(state, sent.message_id)
        return

    if callback_data.action == "back":
        await callback.answer()
        if msg is not None:
            await msg.edit_reply_markup(reply_markup=None)
            await _answer_and_track(
                msg,
                state,
                "Хорошо. Продолжите регистрацию кнопками предыдущего шага.",
            )
        return

    if callback_data.action != "field":
        await callback.answer("Неизвестный выбор.", show_alert=True)
        return

    field = callback_data.field
    allowed = _editable_fields_from_data(data)
    if field not in allowed:
        await callback.answer("Это поле ещё нельзя менять.", show_alert=True)
        return

    current = await state.get_state()
    if current is None:
        await callback.answer("Сессия сбилась. Нажмите /start.", show_alert=True)
        return

    await state.update_data({_EDIT_RETURN_KEY: current})
    await callback.answer()
    if msg is not None:
        await _track_message(state, msg.message_id)
        await msg.edit_reply_markup(reply_markup=None)

    if field == "name":
        await state.set_state(RegistrationStates.waiting_name)
        if msg is not None:
            await _answer_and_track(msg, state, "Введите имя заново.")
        return
    if field == "sex":
        await state.set_state(RegistrationStates.waiting_sex)
        if msg is not None:
            await _answer_and_track(
                msg, state, "Укажите пол заново:", reply_markup=sex_inline_keyboard()
            )
        return
    if field == "age":
        await state.set_state(RegistrationStates.waiting_age)
        if msg is not None:
            await _answer_and_track(msg, state, "Введите возраст заново.")
        return
    if field == "lifestyle":
        await state.set_state(RegistrationStates.waiting_lifestyle)
        if msg is not None:
            await _answer_and_track(
                msg,
                state,
                "Насколько вы активный человек?",
                reply_markup=lifestyle_inline_keyboard(with_edit=False),
            )
        return
    if field == "goal":
        await state.set_state(RegistrationStates.waiting_goal)
        if msg is not None:
            await _answer_and_track(
                msg,
                state,
                "Какую цель вы бы предложили достичь именно для себя?",
                reply_markup=goal_inline_keyboard(with_edit=False),
            )
        return
    if field == "weight":
        await state.set_state(RegistrationStates.waiting_weight)
        if msg is not None:
            await _answer_and_track(msg, state, _WEIGHT_PROMPT)
        return
    if field == "height":
        await state.set_state(RegistrationStates.waiting_height)
        if msg is not None:
            await _answer_and_track(msg, state, _HEIGHT_PROMPT)
        return
    if field == "bad_habits":
        await state.set_state(RegistrationStates.waiting_bad_habits)
        if msg is not None:
            await _answer_and_track(
                msg,
                state,
                _HABITS_PROMPT,
                reply_markup=bad_habits_inline_keyboard(with_edit=False),
            )
        return

    await callback.answer("Неизвестное поле.", show_alert=True)


@router.message(StateFilter(RegistrationStates))
@beartype
async def registration_unexpected_input(message: Message, state: FSMContext) -> None:
    """Подсказать, что делать, если во время регистрации пришло не то сообщение."""
    await _track_message(state, message.message_id)
    current = await state.get_state()
    if current == RegistrationStates.waiting_sex.state:
        await _answer_and_track(
            message, state, "Выберите пол кнопкой под предыдущим сообщением."
        )
    elif current == RegistrationStates.waiting_lifestyle.state:
        await _answer_and_track(
            message, state, "Выберите активность кнопкой под предыдущим сообщением."
        )
    elif current == RegistrationStates.waiting_goal.state:
        await _answer_and_track(
            message, state, "Выберите цель кнопкой под предыдущим сообщением."
        )
    elif current == RegistrationStates.waiting_bad_habits.state:
        await _answer_and_track(
            message, state, "Ответьте кнопкой «Да» или «Нет» под предыдущим сообщением."
        )
    elif current == RegistrationStates.waiting_name.state:
        await _answer_and_track(message, state, "Напишите имя текстом.")
    elif current == RegistrationStates.waiting_age.state:
        await _answer_and_track(message, state, "Введите возраст целым числом.")
    elif current == RegistrationStates.waiting_weight.state:
        await _answer_and_track(
            message,
            state,
            "Введите вес от 40 до 140 кг, например: 72.5",
        )
    elif current == RegistrationStates.waiting_height.state:
        await _answer_and_track(
            message,
            state,
            "Введите рост от 140 до 220 см, например: 175",
        )
    else:
        await _answer_and_track(
            message,
            state,
            "Продолжите регистрацию или нажмите /start, чтобы начать заново.",
        )

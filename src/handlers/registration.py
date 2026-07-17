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
from src.db.repository import create_user, delete_user_by_telegram_id, get_user_by_telegram_id
from src.db.session import get_session_factory
from src.keyboards.main_menu import main_menu_keyboard
from src.keyboards.registration import (
    REGISTER_BUTTON_TEXT,
    RegCleanupCb,
    RegGoalCb,
    RegLifestyleCb,
    RegSexCb,
    RegTzCb,
    cleanup_choice_inline_keyboard,
    goal_inline_keyboard,
    lifestyle_inline_keyboard,
    register_reply_keyboard,
    sex_inline_keyboard,
    timezone_inline_keyboard,
)
from src.parsing.registration import parse_age, parse_name, parse_weight
from src.timezones import format_utc_offset, is_known_offset

logger = logging.getLogger(__name__)

router = Router(name="registration")

_REG_MSG_IDS_KEY = "reg_message_ids"
_CLEANUP_HINT = (
    "Вы можете убрать историю сообщений выше, нажав кнопку ниже ⬇️\n\n"
)
_GREETING_BODY_KEY = "reg_greeting_body"


class RegistrationStates(StatesGroup):
    """Шаги диалога регистрации."""

    waiting_name = State()
    waiting_age = State()
    waiting_sex = State()
    waiting_weight = State()
    waiting_lifestyle = State()
    waiting_goal = State()
    waiting_timezone = State()
    waiting_cleanup_choice = State()


@beartype
def _callback_message(callback: CallbackQuery) -> Message | None:
    """Вернуть Message из callback, если сообщение ещё доступно."""
    if isinstance(callback.message, Message):
        return callback.message
    return None


@beartype
async def _track_message(state: FSMContext, message_id: int) -> None:
    """Запомнить id сообщения, чтобы удалить его после регистрации."""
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
async def _cleanup_messages_above_greeting(
    bot: Bot,
    chat_id: int,
    state: FSMContext,
    *,
    greeting_message_id: int,
    lookback: int = 150,
) -> None:
    """Удалить сообщения выше приветствия (диалог регистрации + недавняя история)."""
    data = await state.get_data()
    raw_ids = data.get(_REG_MSG_IDS_KEY, [])
    ids: list[int] = [item for item in raw_ids if isinstance(item, int)] if isinstance(raw_ids, list) else []

    end_id = greeting_message_id - 1
    if end_id < 1:
        return

    low = min(ids) if ids else end_id
    start_id = max(1, min(low, end_id) - lookback)
    if start_id > end_id:
        return

    to_delete = list(range(start_id, end_id + 1))
    chunk_size = 100
    for offset in range(0, len(to_delete), chunk_size):
        chunk = to_delete[offset : offset + chunk_size]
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
def _build_registration_summary(
    *,
    name: str,
    age: int,
    sex: Sex,
    weight_kg: float,
    lifestyle: Lifestyle,
    goal: Goal,
    offset_minutes: int,
    is_admin: bool,
) -> str:
    """Собрать текст карточки после регистрации (без подсказки про очистку)."""
    summary = (
        "Регистрация завершена!\n\n"
        f"Имя: {name}\n"
        f"Возраст: {age}\n"
        f"Пол: {SEX_LABELS[sex]}\n"
        f"Вес: {weight_kg} кг\n"
        f"Образ жизни: {LIFESTYLE_LABELS[lifestyle]}\n"
        f"Цель: {GOAL_LABELS[goal]}\n"
        f"Часовой пояс: {format_utc_offset(offset_minutes)}"
    )
    if is_admin:
        summary += "\nРоль: администратор"
    return summary


@router.message(CommandStart())
@beartype
async def cmd_start(message: Message, state: FSMContext) -> None:
    """Приветствие: кнопка регистрации или сообщение для уже зарегистрированных."""
    await state.clear()
    user = message.from_user
    if user is None:
        await message.answer("Не удалось определить пользователя.")
        return

    session_factory = get_session_factory()
    async with session_factory() as session:
        existing = await get_user_by_telegram_id(session, user.id)

    if existing is not None:
        welcome = f"С возвращением, {existing.name}! Вы уже зарегистрированы.\n\n"
        welcome += (
            "Чтобы выбрать день для записи питания и тренировок — "
            "команда «Добавить дату» (/add_date)."
        )
        if is_admin_telegram_id(user.id):
            welcome += "\nДля тестов: /reset — удалить профиль."
        await message.answer(welcome, reply_markup=main_menu_keyboard())
        return

    await _track_message(state, message.message_id)
    await _answer_and_track(
        message,
        state,
        "Привет! Я помогу вести учёт питания, веса и тренировок.\n"
        "Для начала нажмите «Зарегистрироваться».",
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
    """Начать опрос: имя → … → цель → часовой пояс."""
    user = message.from_user
    if user is None:
        await message.answer("Не удалось определить пользователя.")
        return

    session_factory = get_session_factory()
    async with session_factory() as session:
        existing = await get_user_by_telegram_id(session, user.id)

    if existing is not None:
        text = f"Вы уже зарегистрированы как {existing.name}."
        if is_admin_telegram_id(user.id):
            text += "\nДля тестов: /reset — удалить профиль."
        await message.answer(text, reply_markup=ReplyKeyboardRemove())
        return

    await _track_message(state, message.message_id)
    await state.set_state(RegistrationStates.waiting_name)
    await _answer_and_track(
        message,
        state,
        "Как вас зовут? Напишите имя (например: Анна).",
        reply_markup=ReplyKeyboardRemove(),
    )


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
    await state.set_state(RegistrationStates.waiting_age)
    await _answer_and_track(message, state, "Сколько вам полных лет? (число от 10 до 100)")


@router.message(StateFilter(RegistrationStates.waiting_age), F.text)
@beartype
async def process_age(message: Message, state: FSMContext) -> None:
    """Принять возраст и предложить выбор пола."""
    if message.text is None:
        return
    await _track_message(state, message.message_id)
    age = parse_age(message.text)
    if age is None:
        await _answer_and_track(message, state, "Введите целое число от 10 до 100.")
        return

    await state.update_data(age=age)
    await state.set_state(RegistrationStates.waiting_sex)
    await _answer_and_track(message, state, "Укажите пол:", reply_markup=sex_inline_keyboard())


@router.callback_query(StateFilter(RegistrationStates.waiting_sex), RegSexCb.filter())
@beartype
async def process_sex(callback: CallbackQuery, callback_data: RegSexCb, state: FSMContext) -> None:
    """Принять пол и спросить вес."""
    try:
        sex = Sex(callback_data.value)
    except ValueError:
        await callback.answer("Некорректный выбор.", show_alert=True)
        return

    await state.update_data(sex=sex.value)
    await state.set_state(RegistrationStates.waiting_weight)
    await callback.answer()
    msg = _callback_message(callback)
    if msg is not None:
        await _track_message(state, msg.message_id)
        await msg.edit_reply_markup(reply_markup=None)
        sent = await msg.answer(
            f"Пол: {SEX_LABELS[sex]}\n\nВведите текущий вес в кг (например: 72.5)."
        )
        await _track_message(state, sent.message_id)


@router.message(StateFilter(RegistrationStates.waiting_weight), F.text)
@beartype
async def process_weight(message: Message, state: FSMContext) -> None:
    """Принять вес и предложить образ жизни."""
    if message.text is None:
        return
    await _track_message(state, message.message_id)
    weight_kg = parse_weight(message.text)
    if weight_kg is None:
        await _answer_and_track(
            message,
            state,
            "Введите вес числом от 20 до 400 кг (например: 70 или 70.5).",
        )
        return

    await state.update_data(weight_kg=weight_kg)
    await state.set_state(RegistrationStates.waiting_lifestyle)
    await _answer_and_track(
        message,
        state,
        "Выберите образ жизни:",
        reply_markup=lifestyle_inline_keyboard(),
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
    await state.set_state(RegistrationStates.waiting_goal)
    await callback.answer()
    msg = _callback_message(callback)
    if msg is not None:
        await _track_message(state, msg.message_id)
        await msg.edit_reply_markup(reply_markup=None)
        sent = await msg.answer(
            f"Образ жизни: {LIFESTYLE_LABELS[lifestyle]}\n\nВыберите цель:",
            reply_markup=goal_inline_keyboard(),
        )
        await _track_message(state, sent.message_id)


@router.callback_query(StateFilter(RegistrationStates.waiting_goal), RegGoalCb.filter())
@beartype
async def process_goal(
    callback: CallbackQuery,
    callback_data: RegGoalCb,
    state: FSMContext,
) -> None:
    """Принять цель и спросить часовой пояс."""
    try:
        goal = Goal(callback_data.value)
    except ValueError:
        await callback.answer("Некорректный выбор.", show_alert=True)
        return

    await state.update_data(goal=goal.value)
    await state.set_state(RegistrationStates.waiting_timezone)
    await callback.answer()
    msg = _callback_message(callback)
    if msg is not None:
        await _track_message(state, msg.message_id)
        await msg.edit_reply_markup(reply_markup=None)
        sent = await msg.answer(
            f"Цель: {GOAL_LABELS[goal]}\n\n"
            "Выберите ваш часовой пояс.\n"
            "Рядом с UTC указан пример города — так проще понять смещение.",
            reply_markup=timezone_inline_keyboard(),
        )
        await _track_message(state, sent.message_id)


@router.callback_query(StateFilter(RegistrationStates.waiting_timezone), RegTzCb.filter())
@beartype
async def process_timezone(
    callback: CallbackQuery,
    callback_data: RegTzCb,
    state: FSMContext,
) -> None:
    """Принять часовой пояс, сохранить профиль, очистить чат и показать итог."""
    offset = callback_data.offset_min
    if not is_known_offset(offset):
        await callback.answer("Неизвестный пояс. Выберите из списка.", show_alert=True)
        return

    user = callback.from_user
    data = await state.get_data()
    name = data.get("name")
    age = data.get("age")
    sex_raw = data.get("sex")
    weight_kg = data.get("weight_kg")
    lifestyle_raw = data.get("lifestyle")
    goal_raw = data.get("goal")

    msg = _callback_message(callback)
    if msg is not None:
        await _track_message(state, msg.message_id)

    if (
        not isinstance(name, str)
        or not isinstance(age, int)
        or not isinstance(sex_raw, str)
        or not isinstance(weight_kg, (int, float))
        or isinstance(weight_kg, bool)
        or not isinstance(lifestyle_raw, str)
        or not isinstance(goal_raw, str)
    ):
        await callback.answer()
        if msg is not None:
            await _answer_and_track(
                msg,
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
        await callback.answer()
        if msg is not None:
            await _answer_and_track(
                msg,
                state,
                "Данные регистрации повреждены. Нажмите /start и начните заново.",
            )
        await state.clear()
        return

    session_factory = get_session_factory()
    try:
        async with session_factory() as session:
            existing = await get_user_by_telegram_id(session, user.id)
            if existing is not None:
                await callback.answer()
                if msg is not None:
                    await msg.edit_reply_markup(reply_markup=None)
                    already = f"Вы уже зарегистрированы как {existing.name}."
                    if is_admin_telegram_id(user.id):
                        already += "\nДля тестов: /reset — удалить профиль."
                    await msg.answer(already)
                await state.clear()
                return

            saved = await create_user(
                session=session,
                telegram_id=user.id,
                name=name,
                age=age,
                sex=sex,
                weight_kg=float(weight_kg),
                lifestyle=lifestyle,
                goal=goal,
                utc_offset_minutes=offset,
            )
    except Exception:
        logger.exception("Не удалось сохранить регистрацию telegram_id=%s", user.id)
        await callback.answer()
        if msg is not None:
            await _answer_and_track(
                msg,
                state,
                "Не удалось сохранить данные. Попробуйте ещё раз позже или нажмите /start.",
            )
        return

    await callback.answer()
    if msg is None:
        await state.clear()
        logger.error("Нет сообщения callback после регистрации telegram_id=%s", user.id)
        return

    bot = msg.bot
    if bot is None:
        await state.clear()
        logger.error("Нет bot в сообщении после регистрации telegram_id=%s", user.id)
        return

    chat_id = msg.chat.id
    await _track_message(state, msg.message_id)

    summary_body = _build_registration_summary(
        name=saved.name,
        age=saved.age,
        sex=sex,
        weight_kg=saved.weight_kg,
        lifestyle=lifestyle,
        goal=goal,
        offset_minutes=offset,
        is_admin=saved.adm,
    )
    await state.update_data({_GREETING_BODY_KEY: summary_body})
    await state.set_state(RegistrationStates.waiting_cleanup_choice)

    greeting_text = _CLEANUP_HINT + summary_body
    await bot.send_message(
        chat_id=chat_id,
        text=greeting_text,
        reply_markup=cleanup_choice_inline_keyboard(),
    )
    logger.info(
        "Регистрация завершена: user_id=%s telegram_id=%s adm=%s",
        saved.id,
        user.id,
        saved.adm,
    )


@router.callback_query(
    StateFilter(RegistrationStates.waiting_cleanup_choice),
    RegCleanupCb.filter(),
)
@beartype
async def process_cleanup_choice(
    callback: CallbackQuery,
    callback_data: RegCleanupCb,
    state: FSMContext,
) -> None:
    """Удалить историю выше приветствия или оставить её."""
    msg = _callback_message(callback)
    if msg is None or msg.bot is None:
        await callback.answer("Сообщение недоступно.", show_alert=True)
        await state.clear()
        return

    data = await state.get_data()
    body_raw = data.get(_GREETING_BODY_KEY)
    greeting_body = body_raw if isinstance(body_raw, str) else "Регистрация завершена!"

    if callback_data.action == "delete":
        await _cleanup_messages_above_greeting(
            msg.bot,
            msg.chat.id,
            state,
            greeting_message_id=msg.message_id,
        )
        await callback.answer("История выше удалена.")
    elif callback_data.action == "keep":
        await callback.answer("Диалог оставлен.")
    else:
        await callback.answer("Неизвестный выбор.", show_alert=True)
        return

    try:
        await msg.edit_text(greeting_body, reply_markup=None)
    except Exception:
        logger.debug("Не удалось обновить приветствие message_id=%s", msg.message_id)
        try:
            await msg.edit_reply_markup(reply_markup=None)
        except Exception:
            logger.debug("Не удалось снять кнопки с приветствия message_id=%s", msg.message_id)

    await state.clear()
    await msg.answer(
        "Меню бота — кнопками ниже.",
        reply_markup=main_menu_keyboard(),
    )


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
            message, state, "Выберите образ жизни кнопкой под предыдущим сообщением."
        )
    elif current == RegistrationStates.waiting_goal.state:
        await _answer_and_track(
            message, state, "Выберите цель кнопкой под предыдущим сообщением."
        )
    elif current == RegistrationStates.waiting_timezone.state:
        await _answer_and_track(
            message, state, "Выберите часовой пояс кнопкой под предыдущим сообщением."
        )
    elif current == RegistrationStates.waiting_cleanup_choice.state:
        await message.answer(
            "Выберите кнопку под приветствием: удалить диалог выше или оставить."
        )
    elif current == RegistrationStates.waiting_name.state:
        await _answer_and_track(message, state, "Напишите имя текстом (например: Анна).")
    elif current == RegistrationStates.waiting_age.state:
        await _answer_and_track(message, state, "Введите возраст числом от 10 до 100.")
    elif current == RegistrationStates.waiting_weight.state:
        await _answer_and_track(message, state, "Введите вес числом, например: 72.5")
    else:
        await _answer_and_track(
            message,
            state,
            "Продолжите регистрацию или нажмите /start, чтобы начать заново.",
        )

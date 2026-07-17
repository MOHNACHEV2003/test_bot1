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
    RegEditCb,
    RegGoalCb,
    RegLifestyleCb,
    RegSexCb,
    RegTzCb,
    cleanup_choice_inline_keyboard,
    edit_fields_inline_keyboard,
    goal_inline_keyboard,
    greeting_edit_inline_keyboard,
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
_EDIT_RETURN_KEY = "edit_return_state"
_PENDING_UTC_KEY = "pending_utc_offset"
_GREETING_MSG_ID_KEY = "greeting_message_id"
_CLEANUP_MSG_ID_KEY = "cleanup_message_id"
_SUPPORT_HINT = (
    "❗ Если вы заметите ошибку в данных позже, напишите нам "
    "(Меню → Поддержка) ❗\n\n"
)
_CLEANUP_HINT = "Вы можете убрать историю сообщений выше, нажав кнопку ниже ⬇️"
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
def _editable_fields_from_data(data: dict[str, object]) -> list[str]:
    """Поля, которые уже есть в FSM и можно исправить."""
    fields: list[str] = []
    if isinstance(data.get("name"), str):
        fields.append("name")
    if isinstance(data.get("age"), int) and not isinstance(data.get("age"), bool):
        fields.append("age")
    if isinstance(data.get("sex"), str):
        fields.append("sex")
    weight = data.get("weight_kg")
    if isinstance(weight, (int, float)) and not isinstance(weight, bool):
        fields.append("weight")
    if isinstance(data.get("lifestyle"), str):
        fields.append("lifestyle")
    if isinstance(data.get("goal"), str):
        fields.append("goal")
    offset = data.get(_PENDING_UTC_KEY)
    if isinstance(offset, int) and not isinstance(offset, bool):
        fields.append("timezone")
    return fields


@beartype
def _summary_from_fsm_data(data: dict[str, object]) -> str | None:
    """Собрать карточку из данных FSM; None, если чего-то не хватает."""
    name = data.get("name")
    age = data.get("age")
    sex_raw = data.get("sex")
    weight_kg = data.get("weight_kg")
    lifestyle_raw = data.get("lifestyle")
    goal_raw = data.get("goal")
    offset = data.get(_PENDING_UTC_KEY)
    if (
        not isinstance(name, str)
        or not isinstance(age, int)
        or isinstance(age, bool)
        or not isinstance(sex_raw, str)
        or not isinstance(weight_kg, (int, float))
        or isinstance(weight_kg, bool)
        or not isinstance(lifestyle_raw, str)
        or not isinstance(goal_raw, str)
        or not isinstance(offset, int)
        or isinstance(offset, bool)
    ):
        return None
    try:
        sex = Sex(sex_raw)
        lifestyle = Lifestyle(lifestyle_raw)
        goal = Goal(goal_raw)
    except ValueError:
        return None
    telegram_id = data.get("telegram_id")
    is_admin = isinstance(telegram_id, int) and is_admin_telegram_id(telegram_id)
    return _build_registration_summary(
        name=name,
        age=age,
        sex=sex,
        weight_kg=float(weight_kg),
        lifestyle=lifestyle,
        goal=goal,
        offset_minutes=offset,
        is_admin=is_admin,
    )


@beartype
def _greeting_text(summary_body: str) -> str:
    """Текст приветствия: предупреждение про поддержку + карточка."""
    return f"{_SUPPORT_HINT}{summary_body}"


@beartype
async def _resume_after_edit(message: Message, state: FSMContext, return_state: str) -> None:
    """Вернуться к шагу регистрации после правки поля."""
    await state.update_data({_EDIT_RETURN_KEY: None})
    if return_state == RegistrationStates.waiting_lifestyle.state:
        await state.set_state(RegistrationStates.waiting_lifestyle)
        await _answer_and_track(
            message,
            state,
            "Продолжите регистрацию — выберите образ жизни:",
            reply_markup=lifestyle_inline_keyboard(with_edit=True),
        )
        return
    if return_state == RegistrationStates.waiting_goal.state:
        await state.set_state(RegistrationStates.waiting_goal)
        await _answer_and_track(
            message,
            state,
            "Продолжите регистрацию — выберите цель:",
            reply_markup=goal_inline_keyboard(with_edit=True),
        )
        return
    if return_state == RegistrationStates.waiting_timezone.state:
        await state.set_state(RegistrationStates.waiting_timezone)
        await _answer_and_track(
            message,
            state,
            "Продолжите регистрацию — выберите часовой пояс.\n"
            "Рядом с UTC указан пример города.",
            reply_markup=timezone_inline_keyboard(with_edit=False),
        )
        return
    if return_state == RegistrationStates.waiting_cleanup_choice.state:
        await state.set_state(RegistrationStates.waiting_cleanup_choice)
        data = await state.get_data()
        # telegram_id для превью роли админа
        if message.from_user is not None:
            await state.update_data(telegram_id=message.from_user.id)
            data = await state.get_data()
        summary = _summary_from_fsm_data(data)
        if summary is None:
            await _answer_and_track(
                message,
                state,
                "Не удалось обновить карточку. Нажмите /start и начните заново.",
            )
            await state.clear()
            return
        await state.update_data({_GREETING_BODY_KEY: summary})
        greeting_id = data.get(_GREETING_MSG_ID_KEY)
        bot = message.bot
        if bot is not None and isinstance(greeting_id, int):
            try:
                await bot.edit_message_text(
                    chat_id=message.chat.id,
                    message_id=greeting_id,
                    text=_greeting_text(summary),
                    reply_markup=greeting_edit_inline_keyboard(),
                )
            except Exception:
                logger.debug("Не удалось обновить приветствие id=%s", greeting_id)
        await _answer_and_track(
            message,
            state,
            "Данные обновлены. При необходимости снова нажмите «Изменить данные» "
            "или выберите, удалять ли диалог выше — сообщением ниже.",
        )
        return
    await state.set_state(RegistrationStates.waiting_lifestyle)
    await _answer_and_track(
        message,
        state,
        "Продолжите регистрацию — выберите образ жизни:",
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
async def _finalize_registration_chat(
    bot: Bot,
    chat_id: int,
    state: FSMContext,
    *,
    greeting_message_id: int,
    delete_above: bool,
    final_text: str,
    extra_message_ids: list[int] | None = None,
) -> None:
    """Оставить одну карточку с нижним меню; при delete_above — стереть и историю выше."""
    data = await state.get_data()
    raw_ids = data.get(_REG_MSG_IDS_KEY, [])
    tracked: list[int] = (
        [item for item in raw_ids if isinstance(item, int)] if isinstance(raw_ids, list) else []
    )
    if extra_message_ids:
        tracked.extend(extra_message_ids)

    to_delete: set[int] = set()

    if delete_above:
        low = min(tracked) if tracked else greeting_message_id
        start_id = max(1, min(low, greeting_message_id) - 150)
        for message_id in range(start_id, greeting_message_id):
            to_delete.add(message_id)

    # Всё после старого приветствия + само старое приветствие (с кнопкой правок)
    high = max(tracked) if tracked else greeting_message_id
    high = max(high, greeting_message_id)
    for message_id in range(greeting_message_id, high + 1):
        to_delete.add(message_id)

    for message_id in tracked:
        to_delete.add(message_id)

    await _delete_message_id_list(bot, chat_id, list(to_delete))

    # Одно сообщение = карточка + reply-меню (кубик «скрыть/показать» в клиенте Telegram)
    await bot.send_message(
        chat_id=chat_id,
        text=final_text,
        reply_markup=main_menu_keyboard(),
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
    if await _try_resume_after_edit(message, state):
        return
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
    if await _try_resume_after_edit(message, state):
        return
    await state.set_state(RegistrationStates.waiting_sex)
    await _answer_and_track(message, state, "Укажите пол:", reply_markup=sex_inline_keyboard())


@router.callback_query(StateFilter(RegistrationStates.waiting_sex), RegSexCb.filter())
@beartype
async def process_sex(callback: CallbackQuery, callback_data: RegSexCb, state: FSMContext) -> None:
    """Принять пол и спросить вес (или вернуться после правки)."""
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
        await state.set_state(RegistrationStates.waiting_weight)
        sent = await msg.answer(
            f"Пол: {SEX_LABELS[sex]}\n\nВведите текущий вес в кг (например: 72.5)."
        )
        await _track_message(state, sent.message_id)
        return
    await state.set_state(RegistrationStates.waiting_weight)


@router.message(StateFilter(RegistrationStates.waiting_weight), F.text)
@beartype
async def process_weight(message: Message, state: FSMContext) -> None:
    """Принять вес и предложить образ жизни (или вернуться после правки)."""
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
    if await _try_resume_after_edit(message, state):
        return
    await state.set_state(RegistrationStates.waiting_lifestyle)
    await _answer_and_track(
        message,
        state,
        "Выберите образ жизни:",
        reply_markup=lifestyle_inline_keyboard(with_edit=True),
    )


@router.callback_query(StateFilter(RegistrationStates.waiting_lifestyle), RegLifestyleCb.filter())
@beartype
async def process_lifestyle(
    callback: CallbackQuery,
    callback_data: RegLifestyleCb,
    state: FSMContext,
) -> None:
    """Принять образ жизни и предложить цель (или вернуться после правки)."""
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
            f"Образ жизни: {LIFESTYLE_LABELS[lifestyle]}\n\nВыберите цель:",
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
    """Принять цель и спросить часовой пояс (или вернуться после правки)."""
    try:
        goal = Goal(callback_data.value)
    except ValueError:
        await callback.answer("Некорректный выбор.", show_alert=True)
        return

    await state.update_data(goal=goal.value)
    await callback.answer()
    msg = _callback_message(callback)
    if msg is not None:
        await _track_message(state, msg.message_id)
        await msg.edit_reply_markup(reply_markup=None)
        if await _try_resume_after_edit(msg, state):
            return
        await state.set_state(RegistrationStates.waiting_timezone)
        sent = await msg.answer(
            f"Цель: {GOAL_LABELS[goal]}\n\n"
            "Выберите ваш часовой пояс.\n"
            "Рядом с UTC указан пример города — так проще понять смещение.",
            reply_markup=timezone_inline_keyboard(with_edit=False),
        )
        await _track_message(state, sent.message_id)
        return
    await state.set_state(RegistrationStates.waiting_timezone)


@router.callback_query(
    StateFilter(
        RegistrationStates.waiting_lifestyle,
        RegistrationStates.waiting_goal,
        RegistrationStates.waiting_cleanup_choice,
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
            current = await state.get_state()
            if current == RegistrationStates.waiting_cleanup_choice.state:
                await _answer_and_track(
                    msg,
                    state,
                    "Хорошо. Можете править данные кнопкой на приветствии "
                    "или выбрать очистку чата сообщением ниже.",
                )
            else:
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
            await _answer_and_track(msg, state, "Введите имя заново (например: Анна).")
        return
    if field == "age":
        await state.set_state(RegistrationStates.waiting_age)
        if msg is not None:
            await _answer_and_track(msg, state, "Введите возраст заново (число от 10 до 100).")
        return
    if field == "sex":
        await state.set_state(RegistrationStates.waiting_sex)
        if msg is not None:
            await _answer_and_track(
                msg, state, "Укажите пол заново:", reply_markup=sex_inline_keyboard()
            )
        return
    if field == "weight":
        await state.set_state(RegistrationStates.waiting_weight)
        if msg is not None:
            await _answer_and_track(
                msg, state, "Введите вес заново в кг (например: 72.5)."
            )
        return
    if field == "lifestyle":
        await state.set_state(RegistrationStates.waiting_lifestyle)
        if msg is not None:
            await _answer_and_track(
                msg,
                state,
                "Выберите образ жизни заново:",
                reply_markup=lifestyle_inline_keyboard(with_edit=False),
            )
        return
    if field == "goal":
        await state.set_state(RegistrationStates.waiting_goal)
        if msg is not None:
            await _answer_and_track(
                msg,
                state,
                "Выберите цель заново:",
                reply_markup=goal_inline_keyboard(with_edit=False),
            )
        return
    if field == "timezone":
        await state.set_state(RegistrationStates.waiting_timezone)
        if msg is not None:
            await _answer_and_track(
                msg,
                state,
                "Выберите часовой пояс заново:",
                reply_markup=timezone_inline_keyboard(with_edit=False),
            )
        return

    await callback.answer("Неизвестное поле.", show_alert=True)


@router.callback_query(StateFilter(RegistrationStates.waiting_timezone), RegTzCb.filter())
@beartype
async def process_timezone(
    callback: CallbackQuery,
    callback_data: RegTzCb,
    state: FSMContext,
) -> None:
    """Принять часовой пояс: правка → возврат; иначе — приветствие + выбор очистки."""
    offset = callback_data.offset_min
    if not is_known_offset(offset):
        await callback.answer("Неизвестный пояс. Выберите из списка.", show_alert=True)
        return

    await state.update_data({_PENDING_UTC_KEY: offset})
    if callback.from_user is not None:
        await state.update_data(telegram_id=callback.from_user.id)

    await callback.answer()
    msg = _callback_message(callback)
    if msg is not None:
        await _track_message(state, msg.message_id)
        await msg.edit_reply_markup(reply_markup=None)
        if await _try_resume_after_edit(msg, state):
            return

    if msg is None or msg.bot is None:
        await state.clear()
        logger.error("Нет сообщения/bot после выбора TZ")
        return

    data = await state.get_data()
    summary_body = _summary_from_fsm_data(data)
    if summary_body is None:
        await _answer_and_track(
            msg,
            state,
            "Данные регистрации потеряны. Нажмите /start и начните заново.",
        )
        await state.clear()
        return

    await state.update_data({_GREETING_BODY_KEY: summary_body})
    await state.set_state(RegistrationStates.waiting_cleanup_choice)

    bot = msg.bot
    chat_id = msg.chat.id
    greeting = await bot.send_message(
        chat_id=chat_id,
        text=_greeting_text(summary_body),
        reply_markup=greeting_edit_inline_keyboard(),
    )
    await _track_message(state, greeting.message_id)

    cleanup = await bot.send_message(
        chat_id=chat_id,
        text=_CLEANUP_HINT,
        reply_markup=cleanup_choice_inline_keyboard(),
    )
    await _track_message(state, cleanup.message_id)
    await state.update_data(
        {
            _GREETING_MSG_ID_KEY: greeting.message_id,
            _CLEANUP_MSG_ID_KEY: cleanup.message_id,
        }
    )
    logger.info(
        "Регистрация: карточка показана, ждём очистку/правки telegram_id=%s",
        callback.from_user.id if callback.from_user else None,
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
    """Сохранить профиль в БД, затем удалить или оставить историю выше приветствия."""
    msg = _callback_message(callback)
    if msg is None or msg.bot is None:
        await callback.answer("Сообщение недоступно.", show_alert=True)
        await state.clear()
        return

    data = await state.get_data()
    name = data.get("name")
    age = data.get("age")
    sex_raw = data.get("sex")
    weight_kg = data.get("weight_kg")
    lifestyle_raw = data.get("lifestyle")
    goal_raw = data.get("goal")
    offset = data.get(_PENDING_UTC_KEY)
    greeting_id = data.get(_GREETING_MSG_ID_KEY)
    body_raw = data.get(_GREETING_BODY_KEY)

    if (
        not isinstance(name, str)
        or not isinstance(age, int)
        or isinstance(age, bool)
        or not isinstance(sex_raw, str)
        or not isinstance(weight_kg, (int, float))
        or isinstance(weight_kg, bool)
        or not isinstance(lifestyle_raw, str)
        or not isinstance(goal_raw, str)
        or not isinstance(offset, int)
        or isinstance(offset, bool)
    ):
        await callback.answer("Данные потеряны. Нажмите /start.", show_alert=True)
        await state.clear()
        return

    try:
        sex = Sex(sex_raw)
        lifestyle = Lifestyle(lifestyle_raw)
        goal = Goal(goal_raw)
    except ValueError:
        await callback.answer("Данные повреждены. Нажмите /start.", show_alert=True)
        await state.clear()
        return

    user = callback.from_user
    session_factory = get_session_factory()
    try:
        async with session_factory() as session:
            existing = await get_user_by_telegram_id(session, user.id)
            if existing is not None:
                await callback.answer()
                await state.clear()
                await msg.answer(f"Вы уже зарегистрированы как {existing.name}.")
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
        await callback.answer("Не удалось сохранить. Попробуйте /start.", show_alert=True)
        return

    greeting_message_id = greeting_id if isinstance(greeting_id, int) else msg.message_id

    if callback_data.action == "delete":
        await callback.answer("Очищаю чат…")
        delete_above = True
    elif callback_data.action == "keep":
        await callback.answer("Оставляю историю выше, убираю лишние сообщения…")
        delete_above = False
    else:
        await callback.answer("Неизвестный выбор.", show_alert=True)
        return

    greeting_body = (
        body_raw
        if isinstance(body_raw, str)
        else _build_registration_summary(
            name=saved.name,
            age=saved.age,
            sex=sex,
            weight_kg=saved.weight_kg,
            lifestyle=lifestyle,
            goal=goal,
            offset_minutes=offset,
            is_admin=saved.adm,
        )
    )

    await _finalize_registration_chat(
        msg.bot,
        msg.chat.id,
        state,
        greeting_message_id=greeting_message_id,
        delete_above=delete_above,
        final_text=greeting_body,
        extra_message_ids=[msg.message_id],
    )
    await state.clear()
    logger.info(
        "Регистрация завершена: user_id=%s telegram_id=%s adm=%s",
        saved.id,
        user.id,
        saved.adm,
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
        await _answer_and_track(
            message,
            state,
            "Можете нажать «Изменить данные» на карточке выше "
            "или выбрать удаление/сохранение диалога в сообщении ниже.",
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

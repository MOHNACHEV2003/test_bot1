from __future__ import annotations

import logging
from datetime import datetime, timezone

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from beartype import beartype

from src.db.repository import get_user_by_telegram_id
from src.db.session import get_session_factory
from src.handlers.day_entry import begin_day_setup, begin_edit_data_menu
from src.keyboards.cabinet import CabinetCb, publish_cabinet_card
from src.keyboards.main_menu import (
    BTN_ABOUT,
    BTN_CABINET,
    BTN_INVITE,
    BTN_SUBSCRIBE,
    BTN_SUPPORT,
)
from src.ui.context_messages import (
    clear_state_keep_ui,
    get_day_entry_message_ids,
    publish_context_message,
    set_day_entry_message_ids,
    sync_header_ids_from_user,
)

logger = logging.getLogger(__name__)

router = Router(name="main_menu")

_STUB = "Раздел «{title}» пока в разработке. Скоро здесь появится функционал."

_ABOUT_TEXT = (
    "Моя цель — честно давать обратную связь по тому, сколько и какой еды вы съели, "
    "чтобы показать, как вы влияете на своё здоровье каждый день.\n"
    "К сожалению, еда и привычки — то из немногого , что подчиняется нашему контролю.\n\n"
    "1️⃣😴 СОН\n"
    "✔️ Во время сна организм избавляется от аденозина "
    "(ключевого гормона, связанного с усталостью)\n"
    "✔️ Сон меньше 5 часов эквивалентен повышению возраста на 10–15 лет: "
    "простуда в 4 раза чаще, тестостерон ниже на 20%, риск развития депрессии +240%. "
    "Самое важное: человек с дефицитом сна не замечает ухудшений первые 15 дней\n"
    "✔️ Кофеин притворяется аденозином и занимает его место в рецепторах — "
    "поэтому вы бодрствуете чуть дольше\n\n"
    "2️⃣💧 ВОДА\n"
    "✔️ Пейте обычную нейтральную воду\n"
    "✔️ Если вы испытываете жажду, ваш мозг уже потерял 30% мощности. "
    "Доводить себя до желания утолить жажду — большая ошибка\n"
    "✔️ Вода выводит шлаки и соли. Потребляете много соли — пейте больше. "
    "Пьёте слишком много, а соли недостаточно — вода будет накапливаться в тканях\n\n"
    "3️⃣🍗 Б-Ж-У\n"
    "✔️ Полноценный рацион снижает до минимума срывы и переедания\n"
    "✔️ Исключите потребление трансжиров (особенно в полуфабрикатах)\n"
    "✔️ Всегда включайте в рацион полноценные белки: мясо, птица, молочные продукты и яйца\n"
    "✔️ Разница между быстрыми и медленными углеводами — только в скорости усвоения. "
    "Быстрые включайте вокруг тренировки\n\n"
    "4️⃣🔥 Калории\n"
    "✔️ По большей части калории нужны для того, чтобы понять, сколько энергии "
    "необходимо для поддержания организма\n"
    "✔️ Подсчёт калорий необязателен. БЖУ даёт более полноценную картину\n\n"
    "5️⃣ 🧮 Как мы подсчитываем основной обмен веществ?\n"
    "По формуле Миффлина — Сен-Жеора. Это наиболее точная формула для расчёта "
    "базального метаболизма. Выведена на основе анализа крупной выборки людей "
    "разного веса и набора привычек.\n"
    "После этого вводится коэффициент физической активности человека.\n"
    "⚠️ Важно! Методы подсчёта стараются делать универсальными для большинства людей. "
    "Если вы:\n"
    "🏋️ профессиональный спортсмен,\n"
    "💪 имеете большую мышечную массу,\n"
    "⚖️ со значительным избытком веса,\n"
    "🏥 находитесь в состоянии тяжёлого заболевания, реабилитации или беременности\n"
    "— в этом случае необходима консультация специалиста и более точные методы, "
    "подходящие именно вам.\n\n"
    "Если вы хотите ввести базовый обмен веществ самостоятельно, воспользуйтесь "
    "соответствующим разделом в Личном кабинете."
)

_CABINET_STUB_TITLES: dict[str, str] = {
    "subscription": "Управление подпиской",
}


@beartype
def _days_since_registration(created_at: datetime) -> int:
    """Сколько полных дней прошло с момента регистрации."""
    now = datetime.now(timezone.utc)
    created = created_at if created_at.tzinfo is not None else created_at.replace(tzinfo=timezone.utc)
    return max(0, (now - created).days)


@beartype
async def _publish_menu_section(
    message: Message,
    state: FSMContext,
    text: str,
) -> None:
    """Показать раздел меню как единственное контекстное окно; сбросить сценарий записи."""
    bot = message.bot
    if bot is None:
        return
    day_ids = await get_day_entry_message_ids(state)
    await publish_context_message(
        bot,
        message.chat.id,
        state,
        text,
        also_delete=day_ids,
    )
    await set_day_entry_message_ids(state, [])
    await clear_state_keep_ui(state, keep_day_entry=False)


@router.message(F.text == BTN_SUBSCRIBE)
@beartype
async def menu_subscribe(message: Message, state: FSMContext) -> None:
    """Заглушка кнопки «Приобрести подписку»."""
    await _publish_menu_section(message, state, _STUB.format(title="Приобрести подписку"))


@router.message(F.text == BTN_CABINET)
@beartype
async def menu_cabinet(message: Message, state: FSMContext) -> None:
    """Показать карточку ЛК; старые контекстные окна и шаги записи удаляются."""
    from_user = message.from_user
    if from_user is None:
        return

    bot = message.bot
    if bot is None:
        return

    session_factory = get_session_factory()
    try:
        async with session_factory() as session:
            user = await get_user_by_telegram_id(session, from_user.id)
    except Exception:
        logger.exception("ЛК: ошибка чтения профиля telegram_id=%s", from_user.id)
        await message.answer("Не удалось открыть личный кабинет. Попробуйте позже.")
        return

    if user is None:
        await message.answer("Сначала /start и регистрация.")
        return

    await sync_header_ids_from_user(state, user)
    day_ids = await get_day_entry_message_ids(state)
    await publish_cabinet_card(
        bot,
        message.chat.id,
        state,
        user,
        _days_since_registration(user.created_at),
        also_delete_message_ids=day_ids,
    )
    await set_day_entry_message_ids(state, [])
    await clear_state_keep_ui(state, keep_day_entry=False)


@router.callback_query(CabinetCb.filter(F.action == "add_entry"))
@beartype
async def cabinet_add_entry(callback: CallbackQuery, state: FSMContext) -> None:
    """Из ЛК открыть поток «Сделать запись» (дата → вес / БЖУ)."""
    from_user = callback.from_user
    msg = callback.message
    if not isinstance(msg, Message) or msg.bot is None:
        await callback.answer("Сообщение недоступно.", show_alert=True)
        return

    session_factory = get_session_factory()
    try:
        async with session_factory() as session:
            user = await get_user_by_telegram_id(session, from_user.id)
    except Exception:
        logger.exception("ЛК запись: ошибка чтения профиля telegram_id=%s", from_user.id)
        await callback.answer("Не удалось начать запись. Попробуйте позже.", show_alert=True)
        return

    if user is None:
        await callback.answer("Сначала /start и регистрация.", show_alert=True)
        return

    await callback.answer()
    await begin_day_setup(
        bot=msg.bot,
        chat_id=msg.chat.id,
        state=state,
        db_user=user,
    )


@router.callback_query(CabinetCb.filter(F.action == "edit_data"))
@beartype
async def cabinet_edit_data(callback: CallbackQuery, state: FSMContext) -> None:
    """Из ЛК открыть подменю «Изменить данные»."""
    msg = callback.message
    if not isinstance(msg, Message) or msg.bot is None:
        await callback.answer("Сообщение недоступно.", show_alert=True)
        return

    await callback.answer()
    await begin_edit_data_menu(
        bot=msg.bot,
        chat_id=msg.chat.id,
        state=state,
    )


@router.callback_query(CabinetCb.filter())
@beartype
async def cabinet_action_stub(
    callback: CallbackQuery,
    callback_data: CabinetCb,
    state: FSMContext,
) -> None:
    """Заглушки остальных кнопок личного кабинета."""
    title = _CABINET_STUB_TITLES.get(callback_data.action)
    if title is None:
        await callback.answer("Неизвестный раздел.", show_alert=True)
        return
    await callback.answer()
    msg = callback.message
    if not isinstance(msg, Message) or msg.bot is None:
        return
    day_ids = await get_day_entry_message_ids(state)
    await publish_context_message(
        msg.bot,
        msg.chat.id,
        state,
        _STUB.format(title=title),
        also_delete=day_ids,
    )
    await set_day_entry_message_ids(state, [])
    await clear_state_keep_ui(state, keep_day_entry=False)


@router.message(F.text == BTN_ABOUT)
@beartype
async def menu_about(message: Message, state: FSMContext) -> None:
    """Показать логику расчёта калорий и БЖУ."""
    await _publish_menu_section(message, state, _ABOUT_TEXT)


@router.message(F.text == BTN_SUPPORT)
@beartype
async def menu_support(message: Message, state: FSMContext) -> None:
    """Заглушка кнопки «Частные вопросы и Поддержка»."""
    await _publish_menu_section(
        message,
        state,
        _STUB.format(title="Частные вопросы и Поддержка"),
    )


@router.message(F.text == BTN_INVITE)
@beartype
async def menu_invite(message: Message, state: FSMContext) -> None:
    """Заглушка кнопки «Пригласить друга»."""
    await _publish_menu_section(message, state, _STUB.format(title="Пригласить друга"))

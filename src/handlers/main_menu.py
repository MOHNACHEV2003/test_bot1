from __future__ import annotations

import logging
from datetime import datetime, timezone

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from beartype import beartype

from src.db.models import User
from src.db.repository import get_user_by_telegram_id
from src.db.session import get_session_factory
from src.handlers.day_entry import begin_day_setup
from src.keyboards.cabinet import CabinetCb, cabinet_inline_keyboard, format_cabinet_text
from src.keyboards.main_menu import (
    BTN_ABOUT,
    BTN_CABINET,
    BTN_INVITE,
    BTN_SUBSCRIBE,
    BTN_SUPPORT,
)

logger = logging.getLogger(__name__)

router = Router(name="main_menu")

_STUB = "Раздел «{title}» пока в разработке. Скоро здесь появится функционал."

_CABINET_STUB_TITLES: dict[str, str] = {
    "stats": "Моя статистика",
    "bonus": "Бонус за друга",
    "subscription": "Управление подпиской",
}


@beartype
def _days_since_registration(created_at: datetime) -> int:
    """Сколько полных дней прошло с момента регистрации."""
    now = datetime.now(timezone.utc)
    created = created_at if created_at.tzinfo is not None else created_at.replace(tzinfo=timezone.utc)
    return max(0, (now - created).days)


@beartype
def _cabinet_message_text(user: User) -> str:
    """Текст карточки ЛК для текущего пользователя."""
    return format_cabinet_text(user, _days_since_registration(user.created_at))


@router.message(F.text == BTN_SUBSCRIBE)
@beartype
async def menu_subscribe(message: Message) -> None:
    """Заглушка кнопки «Приобрести подписку»."""
    await message.answer(_STUB.format(title="Приобрести подписку"))


@router.message(F.text == BTN_CABINET)
@beartype
async def menu_cabinet(message: Message) -> None:
    """Показать карточку личного кабинета с inline-кнопками."""
    from_user = message.from_user
    if from_user is None:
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

    await message.answer(
        _cabinet_message_text(user),
        parse_mode="HTML",
        reply_markup=cabinet_inline_keyboard(),
    )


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


@router.callback_query(CabinetCb.filter())
@beartype
async def cabinet_action_stub(callback: CallbackQuery, callback_data: CabinetCb) -> None:
    """Заглушки остальных кнопок личного кабинета."""
    title = _CABINET_STUB_TITLES.get(callback_data.action)
    if title is None:
        await callback.answer("Неизвестный раздел.", show_alert=True)
        return
    await callback.answer()
    if isinstance(callback.message, Message):
        await callback.message.answer(_STUB.format(title=title))


@router.message(F.text == BTN_ABOUT)
@beartype
async def menu_about(message: Message) -> None:
    """Заглушка кнопки «О боте»."""
    await message.answer(_STUB.format(title="О боте"))


@router.message(F.text == BTN_SUPPORT)
@beartype
async def menu_support(message: Message) -> None:
    """Заглушка кнопки «Частные вопросы и Поддержка»."""
    await message.answer(_STUB.format(title="Частные вопросы и Поддержка"))


@router.message(F.text == BTN_INVITE)
@beartype
async def menu_invite(message: Message) -> None:
    """Заглушка кнопки «Пригласить друга»."""
    await message.answer(_STUB.format(title="Пригласить друга"))

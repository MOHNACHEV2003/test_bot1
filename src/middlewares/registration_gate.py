from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Any  # сигнатура BaseMiddleware в aiogram требует Any

from aiogram import BaseMiddleware
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message, TelegramObject
from beartype import beartype

from src.admin import is_admin_telegram_id
from src.db.repository import get_user_by_telegram_id
from src.db.session import get_session_factory
from src.handlers.registration import RegistrationStates
from src.keyboards.registration import REGISTER_BUTTON_TEXT

logger = logging.getLogger(__name__)

_GATE_HINT = "Сначала /start и регистрация."
_ADMIN_ONLY_HINT = "Команда только для администратора."

# Префиксы CallbackData регистрации (см. keyboards/registration.py)
_REG_CALLBACK_PREFIXES: tuple[str, ...] = (
    "reg_sex",
    "reg_life",
    "reg_goal",
    "reg_tz",
    "reg_clean",
    "reg_edit",
)


@beartype
def _command_name(text: str) -> str | None:
    """Извлечь имя команды из текста (/start, /reset@Bot → start/reset)."""
    if not text.startswith("/"):
        return None
    first_token = text.split(maxsplit=1)[0]
    without_slash = first_token[1:]
    return without_slash.split("@", maxsplit=1)[0].lower()


@beartype
def _is_registration_fsm(raw_state: str | None) -> bool:
    """Проверить, что FSM сейчас на любом шаге регистрации."""
    if raw_state is None:
        return False
    return raw_state.startswith(f"{RegistrationStates.__name__}:")


@beartype
def _is_registration_callback(callback_data: str | None) -> bool:
    """Пропустить callback'и кнопок регистрации (пол / образ жизни / цель)."""
    if callback_data is None:
        return False
    return callback_data.startswith(_REG_CALLBACK_PREFIXES)


@beartype
async def _user_is_registered(telegram_id: int) -> bool:
    """Есть ли пользователь в таблице users."""
    session_factory = get_session_factory()
    async with session_factory() as session:
        db_user = await get_user_by_telegram_id(session, telegram_id)
        return db_user is not None


@beartype
async def _is_allowed_for_guest(
    *,
    event: Message | CallbackQuery,
    raw_state: str | None,
    telegram_id: int,
) -> bool:
    """Разрешён ли апдейт незарегистрированному (регистрация; /reset — только админ)."""
    if _is_registration_fsm(raw_state):
        return True

    if isinstance(event, Message):
        text = event.text
        if text is None:
            return False
        command = _command_name(text)
        if command == "start":
            return True
        if command == "reset":
            return is_admin_telegram_id(telegram_id)
        return text == REGISTER_BUTTON_TEXT

    return _is_registration_callback(event.data)


@beartype
async def _reply_gate_hint(event: Message | CallbackQuery) -> None:
    """Коротко напомнить про регистрацию."""
    if isinstance(event, Message):
        await event.answer(_GATE_HINT)
        return
    await event.answer(_GATE_HINT, show_alert=True)


@beartype
async def _reply_admin_only(event: Message | CallbackQuery) -> None:
    """Сообщить, что команда только для администратора."""
    if isinstance(event, Message):
        await event.answer(_ADMIN_ONLY_HINT)
        return
    await event.answer(_ADMIN_ONLY_HINT, show_alert=True)


class RegistrationGateMiddleware(BaseMiddleware):
    """Шлюз: гости — только регистрация; /reset — только админ."""

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        if not isinstance(event, (Message, CallbackQuery)):
            return await handler(event, data)

        from_user = event.from_user
        if from_user is None:
            return await handler(event, data)

        if isinstance(event, Message) and event.text is not None:
            if _command_name(event.text) == "reset" and not is_admin_telegram_id(from_user.id):
                await _reply_admin_only(event)
                return None

        try:
            is_registered = await _user_is_registered(from_user.id)
        except Exception:
            logger.exception(
                "Шлюз регистрации: ошибка проверки users для telegram_id=%s",
                from_user.id,
            )
            await _reply_gate_hint(event)
            return None

        if is_registered:
            return await handler(event, data)

        state: FSMContext | None = data.get("state")
        raw_state: str | None = data.get("raw_state")
        if raw_state is None and state is not None:
            raw_state = await state.get_state()

        if await _is_allowed_for_guest(
            event=event,
            raw_state=raw_state,
            telegram_id=from_user.id,
        ):
            return await handler(event, data)

        logger.info(
            "Шлюз: отказ незарегистрированному telegram_id=%s",
            from_user.id,
        )
        await _reply_gate_hint(event)
        return None

from __future__ import annotations

from aiogram import F, Router
from aiogram.types import Message
from beartype import beartype

from src.keyboards.main_menu import (
    BTN_ABOUT,
    BTN_CABINET,
    BTN_INVITE,
    BTN_SUBSCRIBE,
    BTN_SUPPORT,
)

router = Router(name="main_menu")

_STUB = "Раздел «{title}» пока в разработке. Скоро здесь появится функционал."


@router.message(F.text == BTN_SUBSCRIBE)
@beartype
async def menu_subscribe(message: Message) -> None:
    """Заглушка кнопки «Приобрести подписку»."""
    await message.answer(_STUB.format(title="Приобрести подписку"))


@router.message(F.text == BTN_CABINET)
@beartype
async def menu_cabinet(message: Message) -> None:
    """Заглушка кнопки «Личный кабинет»."""
    await message.answer(_STUB.format(title="Личный кабинет"))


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

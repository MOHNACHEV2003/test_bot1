from __future__ import annotations

import logging
from typing import Any

from aiogram import Bot
from aiogram.fsm.context import FSMContext
from aiogram.types import InlineKeyboardMarkup, Message, ReplyKeyboardMarkup
from beartype import beartype

from src.db.models import User

logger = logging.getLogger(__name__)

# Активное контекстное окно (ЛК / О боте / заглушка меню и т.п.)
CONTEXT_MSG_IDS_KEY = "context_message_ids"
# Сообщения сценария «Сделать запись» / смена нормы (шаги)
DAY_ENTRY_MSG_IDS_KEY = "day_entry_message_ids"
# Итог смены нормы — отдельный singleton
NORM_MSG_ID_KEY = "norm_summary_message_id"
# Два верхних сообщения после регистрации (защищены от удаления)
HEADER_PROFILE_MSG_ID_KEY = "header_profile_message_id"
HEADER_TARGETS_MSG_ID_KEY = "header_targets_message_id"
# Старый ключ ЛК (миграция при чтении)
_LEGACY_CABINET_MSG_IDS_KEY = "cabinet_message_ids"

ReplyMarkup = InlineKeyboardMarkup | ReplyKeyboardMarkup | None


@beartype
def _as_int_list(raw: object) -> list[int]:
    """Вытащить список int из значения FSM."""
    if not isinstance(raw, list):
        return []
    return [item for item in raw if isinstance(item, int) and not isinstance(item, bool)]


@beartype
def _as_optional_int(raw: object) -> int | None:
    """Вытащить int из значения FSM."""
    if isinstance(raw, int) and not isinstance(raw, bool):
        return raw
    return None


@beartype
async def delete_message_ids(
    bot: Bot,
    chat_id: int,
    message_ids: list[int],
    *,
    exclude: list[int] | None = None,
) -> None:
    """Удалить сообщения пакетами (best effort); exclude не трогаем."""
    skip = set(exclude) if exclude is not None else set()
    unique_ids = sorted({mid for mid in message_ids if mid not in skip})
    if not unique_ids:
        return
    chunk_size = 100
    for offset in range(0, len(unique_ids), chunk_size):
        chunk = unique_ids[offset : offset + chunk_size]
        try:
            await bot.delete_messages(chat_id=chat_id, message_ids=chunk)
        except Exception:
            logger.debug(
                "Пакетное удаление context не удалось chat_id=%s (%s шт.)",
                chat_id,
                len(chunk),
            )
            for message_id in chunk:
                try:
                    await bot.delete_message(chat_id=chat_id, message_id=message_id)
                except Exception:
                    logger.debug(
                        "Не удалось удалить context message_id=%s chat_id=%s",
                        message_id,
                        chat_id,
                    )


@beartype
async def get_header_profile_message_id(state: FSMContext) -> int | None:
    """Id сообщения-карточки профиля в шапке."""
    data = await state.get_data()
    return _as_optional_int(data.get(HEADER_PROFILE_MSG_ID_KEY))


@beartype
async def get_header_targets_message_id(state: FSMContext) -> int | None:
    """Id сообщения с нормой ккал/БЖУ в шапке."""
    data = await state.get_data()
    return _as_optional_int(data.get(HEADER_TARGETS_MSG_ID_KEY))


@beartype
async def set_header_message_ids(
    state: FSMContext,
    *,
    profile_message_id: int,
    targets_message_id: int,
) -> None:
    """Сохранить id шапки в FSM."""
    await state.update_data(
        {
            HEADER_PROFILE_MSG_ID_KEY: profile_message_id,
            HEADER_TARGETS_MSG_ID_KEY: targets_message_id,
        }
    )


@beartype
async def sync_header_ids_from_user(state: FSMContext, user: User) -> None:
    """Подтянуть id шапки из профиля в FSM, если в FSM пусто."""
    data = await state.get_data()
    payload: dict[str, Any] = {}
    if _as_optional_int(data.get(HEADER_PROFILE_MSG_ID_KEY)) is None:
        if user.header_profile_message_id is not None:
            payload[HEADER_PROFILE_MSG_ID_KEY] = user.header_profile_message_id
    if _as_optional_int(data.get(HEADER_TARGETS_MSG_ID_KEY)) is None:
        if user.header_targets_message_id is not None:
            payload[HEADER_TARGETS_MSG_ID_KEY] = user.header_targets_message_id
    if payload:
        await state.update_data(payload)


@beartype
async def get_protected_message_ids(state: FSMContext) -> list[int]:
    """Id сообщений, которые нельзя удалять (шапка регистрации)."""
    protected: list[int] = []
    profile_id = await get_header_profile_message_id(state)
    targets_id = await get_header_targets_message_id(state)
    if profile_id is not None:
        protected.append(profile_id)
    if targets_id is not None:
        protected.append(targets_id)
    return protected


@beartype
async def get_context_message_ids(state: FSMContext) -> list[int]:
    """Вернуть id активного контекстного окна (+ legacy ЛК)."""
    data = await state.get_data()
    ids = _as_int_list(data.get(CONTEXT_MSG_IDS_KEY, []))
    legacy = _as_int_list(data.get(_LEGACY_CABINET_MSG_IDS_KEY, []))
    return sorted(set(ids + legacy))


@beartype
async def set_context_message_ids(state: FSMContext, message_ids: list[int]) -> None:
    """Сохранить id активного контекстного окна; сбросить legacy-ключ ЛК."""
    await state.update_data(
        {
            CONTEXT_MSG_IDS_KEY: sorted(set(message_ids)),
            _LEGACY_CABINET_MSG_IDS_KEY: [],
        }
    )


@beartype
async def get_day_entry_message_ids(state: FSMContext) -> list[int]:
    """Вернуть id сообщений сценария записи / смены нормы."""
    data = await state.get_data()
    return _as_int_list(data.get(DAY_ENTRY_MSG_IDS_KEY, []))


@beartype
async def set_day_entry_message_ids(state: FSMContext, message_ids: list[int]) -> None:
    """Сохранить id сообщений сценария записи."""
    await state.update_data({DAY_ENTRY_MSG_IDS_KEY: sorted(set(message_ids))})


@beartype
async def track_day_entry_message(state: FSMContext, message_id: int) -> None:
    """Добавить id сообщения сценария записи."""
    tracked = await get_day_entry_message_ids(state)
    if message_id not in tracked:
        tracked.append(message_id)
    await state.update_data({DAY_ENTRY_MSG_IDS_KEY: tracked})


@beartype
async def get_norm_message_id(state: FSMContext) -> int | None:
    """Вернуть id последнего сообщения о норме."""
    data = await state.get_data()
    return _as_optional_int(data.get(NORM_MSG_ID_KEY))


@beartype
async def set_norm_message_id(state: FSMContext, message_id: int) -> None:
    """Сохранить id сообщения о норме."""
    await state.update_data({NORM_MSG_ID_KEY: message_id})


@beartype
async def preserve_ui_message_ids(state: FSMContext) -> dict[str, Any]:
    """Снимок id UI до state.clear()."""
    return {
        CONTEXT_MSG_IDS_KEY: await get_context_message_ids(state),
        DAY_ENTRY_MSG_IDS_KEY: await get_day_entry_message_ids(state),
        NORM_MSG_ID_KEY: await get_norm_message_id(state),
        HEADER_PROFILE_MSG_ID_KEY: await get_header_profile_message_id(state),
        HEADER_TARGETS_MSG_ID_KEY: await get_header_targets_message_id(state),
    }


@beartype
async def restore_ui_message_ids(state: FSMContext, snapshot: dict[str, Any]) -> None:
    """Вернуть id UI после state.clear()."""
    context_ids = _as_int_list(snapshot.get(CONTEXT_MSG_IDS_KEY, []))
    day_ids = _as_int_list(snapshot.get(DAY_ENTRY_MSG_IDS_KEY, []))
    payload: dict[str, Any] = {
        CONTEXT_MSG_IDS_KEY: sorted(set(context_ids)),
        DAY_ENTRY_MSG_IDS_KEY: sorted(set(day_ids)),
        _LEGACY_CABINET_MSG_IDS_KEY: [],
    }
    norm_raw = _as_optional_int(snapshot.get(NORM_MSG_ID_KEY))
    if norm_raw is not None:
        payload[NORM_MSG_ID_KEY] = norm_raw
    profile_raw = _as_optional_int(snapshot.get(HEADER_PROFILE_MSG_ID_KEY))
    if profile_raw is not None:
        payload[HEADER_PROFILE_MSG_ID_KEY] = profile_raw
    targets_raw = _as_optional_int(snapshot.get(HEADER_TARGETS_MSG_ID_KEY))
    if targets_raw is not None:
        payload[HEADER_TARGETS_MSG_ID_KEY] = targets_raw
    await state.update_data(payload)


@beartype
async def clear_state_keep_ui(state: FSMContext, *, keep_day_entry: bool = False) -> None:
    """state.clear() с сохранением context/norm/шапки (и опционально day-entry)."""
    snapshot = await preserve_ui_message_ids(state)
    if not keep_day_entry:
        snapshot[DAY_ENTRY_MSG_IDS_KEY] = []
    await state.clear()
    await restore_ui_message_ids(state, snapshot)


@beartype
async def clear_context_messages(
    bot: Bot,
    chat_id: int,
    state: FSMContext,
    *,
    also_delete: list[int] | None = None,
) -> None:
    """Удалить активное контекстное окно (+ доп. id) без отправки нового."""
    old_ids = await get_context_message_ids(state)
    extra = also_delete if also_delete is not None else []
    protected = await get_protected_message_ids(state)
    await delete_message_ids(bot, chat_id, old_ids + extra, exclude=protected)
    await set_context_message_ids(state, [])


@beartype
async def publish_context_message(
    bot: Bot,
    chat_id: int,
    state: FSMContext,
    text: str,
    *,
    reply_markup: ReplyMarkup = None,
    parse_mode: str | None = None,
    also_delete: list[int] | None = None,
) -> Message:
    """Отправить контекстное окно и удалить предыдущие context (+ доп.)."""
    old_ids = await get_context_message_ids(state)
    extra = also_delete if also_delete is not None else []
    protected = await get_protected_message_ids(state)

    sent = await bot.send_message(
        chat_id=chat_id,
        text=text,
        reply_markup=reply_markup,
        parse_mode=parse_mode,
    )

    to_delete = [mid for mid in (old_ids + extra) if mid != sent.message_id]
    await delete_message_ids(bot, chat_id, to_delete, exclude=protected)
    await set_context_message_ids(state, [sent.message_id])
    return sent


@beartype
async def edit_header_targets_message(
    bot: Bot,
    chat_id: int,
    state: FSMContext,
    user: User,
    text: str,
) -> None:
    """Обновить текст шапки с нормой ккал/БЖУ (best effort)."""
    await sync_header_ids_from_user(state, user)
    message_id = await get_header_targets_message_id(state)
    if message_id is None:
        logger.debug(
            "Нет id шапки нормы для правки telegram_id=%s",
            user.telegram_id,
        )
        return
    try:
        await bot.edit_message_text(chat_id=chat_id, message_id=message_id, text=text)
    except Exception:
        logger.debug(
            "Не удалось обновить шапку нормы message_id=%s chat_id=%s",
            message_id,
            chat_id,
        )

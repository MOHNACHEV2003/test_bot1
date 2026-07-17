from __future__ import annotations

import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import BotCommand
from beartype import beartype

from src.config import get_settings
from src.db.session import close_db, init_db
from src.handlers.day_entry import router as day_entry_router
from src.handlers.main_menu import router as main_menu_router
from src.handlers.registration import router as registration_router
from src.handlers.weight import router as weight_router
from src.middlewares.registration_gate import RegistrationGateMiddleware

logger = logging.getLogger(__name__)


@beartype
async def run_bot() -> None:
    """Создать бота и диспетчер, подключить роутеры и запустить long polling."""
    settings = get_settings()

    await init_db(settings.database_url)

    session = AiohttpSession(proxy=settings.proxy_url) if settings.proxy_url else AiohttpSession()
    bot = Bot(token=settings.bot_token, session=session)
    await bot.set_my_commands(
        [
            BotCommand(command="start", description="Старт / регистрация"),
            BotCommand(command="add_date", description="Добавить дату"),
            BotCommand(command="reset", description="Админ: удалить мой профиль"),
        ]
    )
    # MemoryStorage хранит шаги FSM (регистрация) в памяти процесса
    dispatcher = Dispatcher(storage=MemoryStorage())
    # Центральный шлюз: незарегистрированным — только регистрация и /reset
    registration_gate = RegistrationGateMiddleware()
    dispatcher.message.outer_middleware(registration_gate)
    dispatcher.callback_query.outer_middleware(registration_gate)
    # Регистрация → меню → выбор даты → weight (catch-all последним)
    dispatcher.include_router(registration_router)
    dispatcher.include_router(main_menu_router)
    dispatcher.include_router(day_entry_router)
    dispatcher.include_router(weight_router)

    try:
        if settings.proxy_url:
            logger.info("Бот запускается (polling) через прокси...")
        else:
            logger.info("Бот запускается (polling)...")
        await dispatcher.start_polling(bot)
    finally:
        await bot.session.close()
        await close_db()


@beartype
def main() -> None:
    """Точка входа: настроить логирование и запустить асинхронный цикл."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )
    try:
        asyncio.run(run_bot())
    except (KeyboardInterrupt, SystemExit):
        logger.info("Бот остановлен.")


if __name__ == "__main__":
    main()

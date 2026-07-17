from __future__ import annotations

import logging
from pathlib import Path

from beartype import beartype
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from src.db.models import Base

logger = logging.getLogger(__name__)

_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None


@beartype
def _ensure_sqlite_parent_dir(database_url: str) -> None:
    """Создать каталог для файла SQLite, если URL указывает на локальный файл."""
    prefix = "sqlite+aiosqlite:///"
    if not database_url.startswith(prefix):
        return
    raw_path = database_url.removeprefix(prefix)
    # Относительные пути вида ./data/bot.db
    db_path = Path(raw_path)
    if db_path.parent != Path("."):
        db_path.parent.mkdir(parents=True, exist_ok=True)


@beartype
async def init_db(database_url: str) -> None:
    """Создать async-движок, фабрику сессий и таблицы при старте."""
    global _engine, _session_factory

    _ensure_sqlite_parent_dir(database_url)
    _engine = create_async_engine(database_url, echo=False)
    _session_factory = async_sessionmaker(_engine, expire_on_commit=False)

    async with _engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)

    logger.info("База данных инициализирована.")


@beartype
def get_session_factory() -> async_sessionmaker[AsyncSession]:
    """Вернуть фабрику сессий; падает, если init_db ещё не вызывали."""
    if _session_factory is None:
        msg = "База данных не инициализирована. Вызовите init_db() при старте."
        raise RuntimeError(msg)
    return _session_factory


@beartype
async def close_db() -> None:
    """Закрыть соединение с БД."""
    global _engine, _session_factory
    if _engine is not None:
        await _engine.dispose()
    _engine = None
    _session_factory = None

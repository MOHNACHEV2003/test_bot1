from __future__ import annotations

import logging
from pathlib import Path

from beartype import beartype
from sqlalchemy import event, text
from sqlalchemy.engine import Engine
from sqlalchemy.ext.asyncio import (
    AsyncConnection,
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from src.db.models import Base

logger = logging.getLogger(__name__)

_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None


@event.listens_for(Engine, "connect")
def _enable_sqlite_foreign_keys(dbapi_connection: object, _connection_record: object) -> None:
    """Включить проверку FOREIGN KEY в SQLite (по умолчанию выключена)."""
    # dbapi_connection — сырое соединение SQLite; у него есть cursor()
    cursor = dbapi_connection.cursor()  # type: ignore[attr-defined]
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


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
async def _ensure_users_schema_columns(connection: AsyncConnection) -> None:
    """Добавить недостающие колонки users для уже существующей SQLite-базы."""
    result = await connection.execute(text("PRAGMA table_info(users)"))
    columns = {row[1] for row in result.fetchall()}
    if "utc_offset_minutes" not in columns:
        await connection.execute(text("ALTER TABLE users ADD COLUMN utc_offset_minutes INTEGER"))
        logger.info("Добавлена колонка users.utc_offset_minutes")
    if "adm" not in columns:
        await connection.execute(
            text("ALTER TABLE users ADD COLUMN adm BOOLEAN NOT NULL DEFAULT 0")
        )
        logger.info("Добавлена колонка users.adm")
    if "subscription_active" not in columns:
        await connection.execute(
            text("ALTER TABLE users ADD COLUMN subscription_active BOOLEAN NOT NULL DEFAULT 0")
        )
        logger.info("Добавлена колонка users.subscription_active")
    if "balance" not in columns:
        await connection.execute(
            text("ALTER TABLE users ADD COLUMN balance INTEGER NOT NULL DEFAULT 0")
        )
        logger.info("Добавлена колонка users.balance")


@beartype
async def init_db(database_url: str) -> None:
    """Создать async-движок, фабрику сессий и таблицы при старте."""
    global _engine, _session_factory

    _ensure_sqlite_parent_dir(database_url)
    _engine = create_async_engine(database_url, echo=False)
    _session_factory = async_sessionmaker(_engine, expire_on_commit=False)

    async with _engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
        if database_url.startswith("sqlite"):
            await _ensure_users_schema_columns(connection)

    logger.info("База данных инициализирована.")


@beartype
async def reset_all_tables() -> None:
    """Удалить все таблицы и создать заново (полная очистка данных)."""
    if _engine is None:
        msg = "База данных не инициализирована. Вызовите init_db() сначала."
        raise RuntimeError(msg)
    async with _engine.begin() as connection:
        await connection.run_sync(Base.metadata.drop_all)
        await connection.run_sync(Base.metadata.create_all)
    logger.info("Все таблицы пересозданы, данные очищены.")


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

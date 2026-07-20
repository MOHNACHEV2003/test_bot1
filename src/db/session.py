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
    columns_info = result.fetchall()
    columns = {row[1] for row in columns_info}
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
    if "height_cm" not in columns:
        await connection.execute(text("ALTER TABLE users ADD COLUMN height_cm INTEGER"))
        logger.info("Добавлена колонка users.height_cm")
    if "has_bad_habits" not in columns:
        await connection.execute(text("ALTER TABLE users ADD COLUMN has_bad_habits BOOLEAN"))
        logger.info("Добавлена колонка users.has_bad_habits")
    if "target_kcal" not in columns:
        await connection.execute(text("ALTER TABLE users ADD COLUMN target_kcal INTEGER"))
        logger.info("Добавлена колонка users.target_kcal")
    if "target_proteins" not in columns:
        await connection.execute(text("ALTER TABLE users ADD COLUMN target_proteins INTEGER"))
        logger.info("Добавлена колонка users.target_proteins")
    if "target_fats" not in columns:
        await connection.execute(text("ALTER TABLE users ADD COLUMN target_fats INTEGER"))
        logger.info("Добавлена колонка users.target_fats")
    if "target_carbs" not in columns:
        await connection.execute(text("ALTER TABLE users ADD COLUMN target_carbs INTEGER"))
        logger.info("Добавлена колонка users.target_carbs")
    if "header_profile_message_id" not in columns:
        await connection.execute(
            text("ALTER TABLE users ADD COLUMN header_profile_message_id INTEGER")
        )
        logger.info("Добавлена колонка users.header_profile_message_id")
    if "header_targets_message_id" not in columns:
        await connection.execute(
            text("ALTER TABLE users ADD COLUMN header_targets_message_id INTEGER")
        )
        logger.info("Добавлена колонка users.header_targets_message_id")

    await _ensure_weight_kg_nullable(connection)
    await _ensure_daily_entries_gym_column(connection)


@beartype
async def _ensure_daily_entries_gym_column(connection: AsyncConnection) -> None:
    """Добавить daily_entries.gym (nullable bool) для существующей SQLite-базы."""
    result = await connection.execute(text("PRAGMA table_info(daily_entries)"))
    columns = {row[1] for row in result.fetchall()}
    if "gym" in columns:
        return
    await connection.execute(text("ALTER TABLE daily_entries ADD COLUMN gym BOOLEAN"))
    logger.info("Добавлена колонка daily_entries.gym")


@beartype
async def _ensure_weight_kg_nullable(connection: AsyncConnection) -> None:
    """SQLite: сделать users.weight_kg nullable (фаза 1 сохраняет профиль без веса)."""
    result = await connection.execute(text("PRAGMA table_info(users)"))
    rows = result.fetchall()
    weight_row = next((row for row in rows if row[1] == "weight_kg"), None)
    if weight_row is None:
        return
    # PRAGMA table_info: (cid, name, type, notnull, dflt_value, pk)
    if int(weight_row[3]) == 0:
        return

    logger.info("Миграция: users.weight_kg NOT NULL → NULL (пересоздание таблицы)")
    # FK на users мешают DROP — временно отключаем.
    await connection.execute(text("PRAGMA foreign_keys=OFF"))
    await connection.execute(
        text(
            """
            CREATE TABLE users_new (
                id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
                telegram_id INTEGER NOT NULL,
                name VARCHAR(100) NOT NULL,
                age INTEGER NOT NULL,
                sex VARCHAR(16) NOT NULL,
                weight_kg FLOAT,
                height_cm INTEGER,
                has_bad_habits BOOLEAN,
                target_kcal INTEGER,
                target_proteins INTEGER,
                target_fats INTEGER,
                target_carbs INTEGER,
                lifestyle VARCHAR(32) NOT NULL,
                goal VARCHAR(32) NOT NULL,
                utc_offset_minutes INTEGER,
                adm BOOLEAN NOT NULL DEFAULT 0,
                subscription_active BOOLEAN NOT NULL DEFAULT 0,
                balance INTEGER NOT NULL DEFAULT 0,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL
            )
            """
        )
    )
    await connection.execute(
        text(
            """
            INSERT INTO users_new (
                id, telegram_id, name, age, sex, weight_kg, height_cm,
                has_bad_habits, target_kcal, target_proteins, target_fats, target_carbs,
                lifestyle, goal, utc_offset_minutes,
                adm, subscription_active, balance, created_at
            )
            SELECT
                id, telegram_id, name, age, sex, weight_kg, height_cm,
                has_bad_habits, target_kcal, target_proteins, target_fats, target_carbs,
                lifestyle, goal, utc_offset_minutes,
                adm, subscription_active, balance, created_at
            FROM users
            """
        )
    )
    await connection.execute(text("DROP TABLE users"))
    await connection.execute(text("ALTER TABLE users_new RENAME TO users"))
    await connection.execute(
        text("CREATE UNIQUE INDEX IF NOT EXISTS ix_users_telegram_id ON users (telegram_id)")
    )
    await connection.execute(text("PRAGMA foreign_keys=ON"))
    logger.info("Миграция users.weight_kg завершена")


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

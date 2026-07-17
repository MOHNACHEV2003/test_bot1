from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Float, Integer, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """Базовый класс моделей SQLAlchemy."""


class DailyEntry(Base):
    """Дневная запись: вес и/или питание (БЖУ + ккал)."""

    __tablename__ = "daily_entries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer, index=True)
    weight: Mapped[float | None] = mapped_column(Float, nullable=True)
    proteins: Mapped[int | None] = mapped_column(Integer, nullable=True)
    fats: Mapped[int | None] = mapped_column(Integer, nullable=True)
    carbs: Mapped[int | None] = mapped_column(Integer, nullable=True)
    kkals: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Имя колонки в БД — datetime; в Python атрибут datetime_
    datetime_: Mapped[datetime] = mapped_column(
        "datetime",
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

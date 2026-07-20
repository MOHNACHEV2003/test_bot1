from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    """Базовый класс моделей SQLAlchemy."""


class User(Base):
    """Профиль пользователя после регистрации в боте."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    telegram_id: Mapped[int] = mapped_column(Integer, unique=True, index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    age: Mapped[int] = mapped_column(Integer, nullable=False)
    sex: Mapped[str] = mapped_column(String(16), nullable=False)
    # Вес и рост заполняются во 2-й фазе регистрации.
    weight_kg: Mapped[float | None] = mapped_column(Float, nullable=True)
    height_cm: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Алкоголь / курение (даже редко) — один флаг «да/нет».
    has_bad_habits: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    # Целевые ккал (Миффлин–Сан Жеор × активность ± цель).
    target_kcal: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Целевые БЖУ (г); задаются при регистрации или ручной смене нормы.
    target_proteins: Mapped[int | None] = mapped_column(Integer, nullable=True)
    target_fats: Mapped[int | None] = mapped_column(Integer, nullable=True)
    target_carbs: Mapped[int | None] = mapped_column(Integer, nullable=True)
    lifestyle: Mapped[str] = mapped_column(String(32), nullable=False)
    goal: Mapped[str] = mapped_column(String(32), nullable=False)
    # Смещение от UTC в минутах (например 180 = UTC+3). None — ещё не выбирал.
    utc_offset_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # True для telegram_id из ADMIN_TELEGRAM_IDS (выставляется при регистрации).
    adm: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Пока без оплаты: всегда False при создании; позже — логика подписки.
    subscription_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Баланс в рублях (целое число).
    balance: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # Два верхних сообщения после регистрации (не удалять; targets — редактировать).
    header_profile_message_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    header_targets_message_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    daily_entries: Mapped[list[DailyEntry]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
    )
    registration_progress: Mapped[RegistrationProgress | None] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
        uselist=False,
    )
    target_change_logs: Mapped[list[TargetChangeLog]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
    )


class RegistrationProgress(Base):
    """Прогресс двухфазной регистрации пользователя."""

    __tablename__ = "registration_progress"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        unique=True,
        index=True,
        nullable=False,
    )
    finish_1st: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    finish_2nd: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    user: Mapped[User] = relationship(back_populates="registration_progress")


class TargetChangeLog(Base):
    """История ручных смен целевых ккал/БЖУ (лимит 2 раза в месяц)."""

    __tablename__ = "target_change_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    old_kcal: Mapped[int | None] = mapped_column(Integer, nullable=True)
    new_kcal: Mapped[int] = mapped_column(Integer, nullable=False)
    old_proteins: Mapped[int | None] = mapped_column(Integer, nullable=True)
    new_proteins: Mapped[int] = mapped_column(Integer, nullable=False)
    old_fats: Mapped[int | None] = mapped_column(Integer, nullable=True)
    new_fats: Mapped[int] = mapped_column(Integer, nullable=False)
    old_carbs: Mapped[int | None] = mapped_column(Integer, nullable=True)
    new_carbs: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    user: Mapped[User] = relationship(back_populates="target_change_logs")


class DailyEntry(Base):
    """Дневная запись: вес, питание (БЖУ + ккал) и/или тренировка."""

    __tablename__ = "daily_entries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # Связь с users.id (не с telegram_id)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    weight: Mapped[float | None] = mapped_column(Float, nullable=True)
    proteins: Mapped[int | None] = mapped_column(Integer, nullable=True)
    fats: Mapped[int | None] = mapped_column(Integer, nullable=True)
    carbs: Mapped[int | None] = mapped_column(Integer, nullable=True)
    kkals: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Тренировка: True/False = заполнено; NULL = ещё не отмечали.
    gym: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    # Имя колонки в БД — datetime; в Python атрибут datetime_
    datetime_: Mapped[datetime] = mapped_column(
        "datetime",
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    user: Mapped[User] = relationship(back_populates="daily_entries")

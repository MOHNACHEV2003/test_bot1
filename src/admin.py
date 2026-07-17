from __future__ import annotations

from beartype import beartype

# Telegram ID владельца бота (исключение из правила «не хардкодить user_id»).
ADMIN_TELEGRAM_ID: int = 725185309


@beartype
def is_admin_telegram_id(telegram_id: int) -> bool:
    """Проверить, что это аккаунт администратора."""
    return telegram_id == ADMIN_TELEGRAM_ID

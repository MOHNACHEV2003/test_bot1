from __future__ import annotations

from beartype import beartype

# Telegram ID администраторов бота (исключение из правила «не хардкодить user_id»).
ADMIN_TELEGRAM_IDS: frozenset[int] = frozenset(
    {
        725185309,
        1100882812,
    }
)


@beartype
def is_admin_telegram_id(telegram_id: int) -> bool:
    """Проверить, что это аккаунт администратора."""
    return telegram_id in ADMIN_TELEGRAM_IDS

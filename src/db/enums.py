from __future__ import annotations

from enum import StrEnum


class Sex(StrEnum):
    """Пол пользователя."""

    MALE = "male"
    FEMALE = "female"


class Lifestyle(StrEnum):
    """Образ жизни: от сидячего до высокой спортивной активности."""

    SEDENTARY = "sedentary"
    LIGHT = "light"
    MODERATE = "moderate"
    HIGH = "high"


class Goal(StrEnum):
    """Цель пользователя по питанию и форме."""

    LOSE_WEIGHT = "lose_weight"
    GAIN_MUSCLE = "gain_muscle"
    MAINTAIN = "maintain"
    IMPROVE_HEALTH = "improve_health"


# Подписи для кнопок и сообщений бота
SEX_LABELS: dict[Sex, str] = {
    Sex.MALE: "Мужской",
    Sex.FEMALE: "Женский",
}

LIFESTYLE_LABELS: dict[Lifestyle, str] = {
    Lifestyle.SEDENTARY: "Сидячий — мало движения",
    Lifestyle.LIGHT: "Лёгкая активность — прогулки",
    Lifestyle.MODERATE: "Умеренная — тренировки 2–3 раза/нед.",
    Lifestyle.HIGH: "Высокая — спорт почти каждый день",
}

GOAL_LABELS: dict[Goal, str] = {
    Goal.LOSE_WEIGHT: "Похудеть",
    Goal.GAIN_MUSCLE: "Набрать мышечную массу",
    Goal.MAINTAIN: "Поддерживать текущий вес",
    Goal.IMPROVE_HEALTH: "Улучшить самочувствие и привычки",
}

# Коэффициенты активности (TDEE = BMR × коэффициент).
LIFESTYLE_MULTIPLIERS: dict[Lifestyle, float] = {
    Lifestyle.SEDENTARY: 1.2,
    Lifestyle.LIGHT: 1.375,
    Lifestyle.MODERATE: 1.465,
    Lifestyle.HIGH: 1.55,
}

# Сдвиг целевых ккал относительно TDEE.
GOAL_KCAL_DELTA: dict[Goal, int] = {
    Goal.LOSE_WEIGHT: -150,
    Goal.GAIN_MUSCLE: 150,
    Goal.MAINTAIN: 0,
    Goal.IMPROVE_HEALTH: 0,
}

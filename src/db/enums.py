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


# Короткие подписи на кнопках выбора пола
SEX_BUTTON_LABELS: dict[Sex, str] = {
    Sex.MALE: "М",
    Sex.FEMALE: "Ж",
}

# Подписи для карточек и сообщений
SEX_LABELS: dict[Sex, str] = {
    Sex.MALE: "Мужской",
    Sex.FEMALE: "Женский",
}

LIFESTYLE_LABELS: dict[Lifestyle, str] = {
    Lifestyle.SEDENTARY: "Я мало двигаюсь",
    Lifestyle.LIGHT: "Часто устраиваю себе лёгкие прогулки",
    Lifestyle.MODERATE: "Занимаюсь спортом для себя, 2–3 раза в неделю",
    Lifestyle.HIGH: "Спорт и высокие нагрузки — каждый день",
}

GOAL_LABELS: dict[Goal, str] = {
    Goal.LOSE_WEIGHT: "Хочу похудеть",
    Goal.GAIN_MUSCLE: "Хочу набрать мышечную массу",
    Goal.MAINTAIN: "Мне нравится моя форма — хочу её поддерживать",
    Goal.IMPROVE_HEALTH: "Чувствую себя не очень — хочу улучшить настроение",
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

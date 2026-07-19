from __future__ import annotations

from beartype import beartype

from src.db.enums import GOAL_KCAL_DELTA, LIFESTYLE_MULTIPLIERS, Goal, Lifestyle, Sex


@beartype
def calc_bmr_mifflin(*, weight_kg: float, height_cm: int, age: int, sex: Sex) -> float:
    """Основной обмен по формуле Миффлина–Сан Жеора."""
    base = (10.0 * weight_kg) + (6.25 * float(height_cm)) - (5.0 * float(age))
    if sex is Sex.MALE:
        return base + 5.0
    return base - 161.0


@beartype
def calc_target_kcal(
    *,
    weight_kg: float,
    height_cm: int,
    age: int,
    sex: Sex,
    lifestyle: Lifestyle,
    goal: Goal,
) -> int:
    """Целевые ккал: BMR × активность ± цель (округление до целых)."""
    bmr = calc_bmr_mifflin(weight_kg=weight_kg, height_cm=height_cm, age=age, sex=sex)
    tdee = bmr * LIFESTYLE_MULTIPLIERS[lifestyle]
    return int(round(tdee + float(GOAL_KCAL_DELTA[goal])))

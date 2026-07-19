from __future__ import annotations

from dataclasses import dataclass

from beartype import beartype

from src.db.enums import GOAL_KCAL_DELTA, LIFESTYLE_MULTIPLIERS, Goal, Lifestyle, Sex

# Ккал на грамм макронутриента.
_KCAL_PER_G_PROTEIN: int = 4
_KCAL_PER_G_FAT: int = 9
_KCAL_PER_G_CARB: int = 4

# Нормы на кг массы тела.
_PROTEIN_G_PER_KG: float = 2.0
_FAT_G_PER_KG: float = 1.1


@dataclass(frozen=True, slots=True)
class MacroTargets:
    """Целевые ккал и граммы БЖУ."""

    target_kcal: int
    proteins_g: int
    fats_g: int
    carbs_g: int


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


@beartype
def calc_macro_targets(*, weight_kg: float, target_kcal: int) -> MacroTargets:
    """БЖУ: белок 2 г/кг, жир ≤1.1 г/кг, остаток ккал — углеводы."""
    proteins_g = int(round(_PROTEIN_G_PER_KG * weight_kg))
    fats_g = int(round(_FAT_G_PER_KG * weight_kg))
    used_kcal = proteins_g * _KCAL_PER_G_PROTEIN + fats_g * _KCAL_PER_G_FAT
    remaining_kcal = target_kcal - used_kcal
    carbs_g = max(0, int(round(remaining_kcal / float(_KCAL_PER_G_CARB))))
    return MacroTargets(
        target_kcal=target_kcal,
        proteins_g=proteins_g,
        fats_g=fats_g,
        carbs_g=carbs_g,
    )


@beartype
def calc_nutrition_targets(
    *,
    weight_kg: float,
    height_cm: int,
    age: int,
    sex: Sex,
    lifestyle: Lifestyle,
    goal: Goal,
) -> MacroTargets:
    """Полный расчёт: целевые ккал и граммы БЖУ."""
    target_kcal = calc_target_kcal(
        weight_kg=weight_kg,
        height_cm=height_cm,
        age=age,
        sex=sex,
        lifestyle=lifestyle,
        goal=goal,
    )
    return calc_macro_targets(weight_kg=weight_kg, target_kcal=target_kcal)

from __future__ import annotations

from beartype import beartype

from src.db.models import User
from src.nutrition.calorie_target import MacroTargets, calc_macro_targets

# Пороги отклонения (%): мягкий → ✅, жёсткий → одна стрелка, выше → две.
_KCAL_SOFT_PCT: float = 5.0
_KCAL_HARD_PCT: float = 15.0
_MACRO_SOFT_PCT: float = 10.0
_MACRO_HARD_PCT: float = 20.0


@beartype
def targets_from_user(user: User) -> MacroTargets | None:
    """Норма из профиля: ручная P/F/C или пересчёт по весу и target_kcal."""
    if user.target_kcal is None:
        return None
    if (
        user.target_proteins is not None
        and user.target_fats is not None
        and user.target_carbs is not None
    ):
        return MacroTargets(
            target_kcal=user.target_kcal,
            proteins_g=user.target_proteins,
            fats_g=user.target_fats,
            carbs_g=user.target_carbs,
        )
    if user.weight_kg is None:
        return None
    return calc_macro_targets(weight_kg=float(user.weight_kg), target_kcal=user.target_kcal)


@beartype
def deviation_marker(
    actual: float,
    target: float,
    *,
    soft_pct: float,
    hard_pct: float,
) -> str:
    """Символ отклонения: галочка или стрелки вверх/вниз."""
    if target == 0.0:
        return "✅"
    pct = (actual - target) / target * 100.0
    abs_pct = abs(pct)
    if abs_pct <= soft_pct:
        return "✅"
    arrows = 1 if abs_pct <= hard_pct else 2
    if pct < 0.0:
        return "⬇️" * arrows
    return "⬆️" * arrows


@beartype
def format_norm_comparison_block(
    *,
    actual_kcal: int | None,
    actual_proteins: int | None,
    actual_fats: int | None,
    actual_carbs: int | None,
    targets: MacroTargets,
) -> str | None:
    """Блок «Сравнение с нормой»; None, если нет фактических БЖУ."""
    if actual_proteins is None or actual_fats is None or actual_carbs is None:
        return None

    lines: list[str] = ["Сравнение с нормой:"]
    if actual_kcal is not None:
        marker = deviation_marker(
            float(actual_kcal),
            float(targets.target_kcal),
            soft_pct=_KCAL_SOFT_PCT,
            hard_pct=_KCAL_HARD_PCT,
        )
        lines.append(f"🔥 ккал {actual_kcal} / {targets.target_kcal} {marker}")

    p_marker = deviation_marker(
        float(actual_proteins),
        float(targets.proteins_g),
        soft_pct=_MACRO_SOFT_PCT,
        hard_pct=_MACRO_HARD_PCT,
    )
    lines.append(f"🥩 Б {actual_proteins} / {targets.proteins_g} {p_marker}")

    f_marker = deviation_marker(
        float(actual_fats),
        float(targets.fats_g),
        soft_pct=_MACRO_SOFT_PCT,
        hard_pct=_MACRO_HARD_PCT,
    )
    lines.append(f"🥑 Ж {actual_fats} / {targets.fats_g} {f_marker}")

    c_marker = deviation_marker(
        float(actual_carbs),
        float(targets.carbs_g),
        soft_pct=_MACRO_SOFT_PCT,
        hard_pct=_MACRO_HARD_PCT,
    )
    lines.append(f"🍞 У {actual_carbs} / {targets.carbs_g} {c_marker}")

    return "\n".join(lines)

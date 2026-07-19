from __future__ import annotations

from src.nutrition.calorie_target import (
    MacroTargets,
    calc_macro_targets,
    calc_nutrition_targets,
    calc_target_kcal,
)
from src.nutrition.deviation import (
    deviation_marker,
    format_norm_comparison_block,
    targets_from_user,
)

__all__ = [
    "MacroTargets",
    "calc_macro_targets",
    "calc_nutrition_targets",
    "calc_target_kcal",
    "deviation_marker",
    "format_norm_comparison_block",
    "targets_from_user",
]

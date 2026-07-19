from __future__ import annotations

from beartype import beartype

_HABITS_NONE_NOTE = (
    "Отсутствие вредных привычек — это прекрасно! "
    "А для нас это означает, что рекомендации будут более точными"
)
_HABITS_YES_NOTE = (
    "Вредные привычки могут некоторым образом искажать результаты и рекомендации, "
    "в разделе «О боте» мы затронули эту тему и дали пояснения"
)


@beartype
def build_target_kcal_message(
    *,
    target_kcal: int,
    proteins_g: int,
    fats_g: int,
    carbs_g: int,
    has_bad_habits: bool,
) -> str:
    """Текст шапки с нормой ккал/БЖУ (после регистрации и при смене нормы)."""
    habits_note = _HABITS_YES_NOTE if has_bad_habits else _HABITS_NONE_NOTE
    return (
        "С учётом ваших данных и пожеланий, средний объём потребления в сутки "
        "должен быть примерно таким:\n"
        f"🔥 около {target_kcal} ккал в сутки.\n"
        f"🥩 Белки: {proteins_g} г\n"
        f"🥑 Жиры: {fats_g} г\n"
        f"🍞 Углеводы: {carbs_g} г\n"
        f"{habits_note}\n"
        "Если у вас остались вопросы к тому, как мы получаем значения, "
        "в нижнем меню есть кнопка «О боте» — там мы ответили на большинство вопросов"
    )

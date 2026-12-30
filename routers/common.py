"""Общие компоненты: клавиатуры, FSM-состояния, вспомогательные функции."""

from aiogram.types import InlineKeyboardButton
from aiogram.utils.keyboard import InlineKeyboardBuilder
from aiogram.fsm.state import State, StatesGroup

# --- ЦЕЛЕВЫЕ ЗНАЧЕНИЯ КБЖУ ---
DAILY_GOALS = {
    "calories": 2000,
    "proteins": 100,
    "fats": 70,
    "carbs": 250,
}


# --- FSM СОСТОЯНИЯ ---

class AnalysisState(StatesGroup):
    waiting_for_photo = State()


class MealAnalysisState(StatesGroup):
    waiting_for_mode = State()
    waiting_for_photo = State()
    waiting_for_text = State()
    waiting_for_confirmation = State()
    waiting_for_clarification = State()


class ReminderSetupState(StatesGroup):
    asking_enabled = State()
    waiting_for_time = State()


class ProfileSetupState(StatesGroup):
    asking_weight = State()
    asking_height = State()
    asking_age = State()
    asking_gender = State()
    asking_activity = State()
    asking_goal = State()


class ProfileSetupStateExtended(StatesGroup):
    asking_target_weight = State()
    asking_weigh_in_day = State()


class WeightInputState(StatesGroup):
    waiting_for_weight = State()


class WorkoutState(StatesGroup):
    """Состояния для ввода тренировки."""
    choosing_category = State()
    choosing_exercise = State()
    input_distance = State()
    input_duration = State()
    input_sets = State()
    input_reps = State()
    input_plank_time = State()
    review_session = State()  # Просмотр текущей сессии


# --- КЛАВИАТУРЫ ---

def get_main_menu_keyboard():
    """Главное меню — 9 кнопок."""
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="📸 Проверить этикетку", callback_data="new_check"))
    builder.row(InlineKeyboardButton(text="🍽️ Оценить блюдо", callback_data="analyze_meal"))
    builder.row(InlineKeyboardButton(text="💪 Тренировки", callback_data="workouts_menu"))
    builder.row(InlineKeyboardButton(text="⚖️ Мой вес", callback_data="my_weight"))
    builder.row(InlineKeyboardButton(text="📊 Отчет за сегодня", callback_data="today_meals"))
    builder.row(InlineKeyboardButton(text="👤 Профиль и цели", callback_data="profile_menu"))
    builder.row(InlineKeyboardButton(text="🎮 Мои достижения", callback_data="achievements_menu"))
    builder.row(InlineKeyboardButton(text="⏰ Напоминания", callback_data="reminders_menu"))
    builder.row(InlineKeyboardButton(text="📋 Все команды", callback_data="all_commands"))
    return builder.as_markup()


def get_all_commands_keyboard():
    """Подменю 'Все команды'."""
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="📸 Проверить этикетку", callback_data="new_check"))
    builder.row(InlineKeyboardButton(text="🍽️ Оценить блюдо", callback_data="analyze_meal"))
    builder.row(InlineKeyboardButton(text="💪 Тренировки", callback_data="workouts_menu"))
    builder.row(InlineKeyboardButton(text="⚖️ Мой вес", callback_data="my_weight"))
    builder.row(InlineKeyboardButton(text="📊 Отчет за сегодня", callback_data="today_meals"))
    builder.row(InlineKeyboardButton(text="📅 Отчёт за неделю", callback_data="week_report"))
    builder.row(InlineKeyboardButton(text="👤 Профиль и цели", callback_data="profile_menu"))
    builder.row(InlineKeyboardButton(text="🎮 Мои достижения", callback_data="achievements_menu"))
    builder.row(InlineKeyboardButton(text="🏆 Магазин призов", callback_data="shop_stub"))
    builder.row(InlineKeyboardButton(text="⏰ Напоминания", callback_data="reminders_menu"))
    builder.row(InlineKeyboardButton(text="ℹ️ Инфо", callback_data="info"))
    builder.row(InlineKeyboardButton(text="🔙 Назад в меню", callback_data="back_to_menu"))
    return builder.as_markup()


def get_meal_mode_keyboard():
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(text="📷 Фото", callback_data="meal_mode_photo"),
        InlineKeyboardButton(text="✍️ Текстом", callback_data="meal_mode_text"),
    )
    builder.row(InlineKeyboardButton(text="🔙 Назад", callback_data="back_to_menu"))
    return builder.as_markup()


def get_confirmation_keyboard():
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(text="✅ Всё верно", callback_data="meal_confirm"),
        InlineKeyboardButton(text="✏️ Уточнить", callback_data="meal_clarify"),
    )
    return builder.as_markup()


def get_reminder_ask_keyboard():
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(text="✅ Да, напоминать", callback_data="remind_yes"),
        InlineKeyboardButton(text="❌ Нет, спасибо", callback_data="remind_no"),
    )
    return builder.as_markup()


def get_reminders_menu_keyboard():
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="⏰ Изменить время", callback_data="remind_change_time"))
    builder.row(InlineKeyboardButton(text="🔙 Назад в меню", callback_data="back_to_menu"))
    return builder.as_markup()


def get_reminder_meal_choice_keyboard():
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="🥐 Завтрак", callback_data="remind_time_breakfast"))
    builder.row(InlineKeyboardButton(text="🍲 Обед", callback_data="remind_time_lunch"))
    builder.row(InlineKeyboardButton(text="🍽️ Ужин", callback_data="remind_time_dinner"))
    builder.row(InlineKeyboardButton(text="🔙 Назад", callback_data="reminders_menu"))
    return builder.as_markup()


def get_workout_category_keyboard():
    """Клавиатура выбора категории тренировки."""
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="🏃 Кардио", callback_data="cat_cardio"))
    builder.row(InlineKeyboardButton(text="💪 Силовые", callback_data="cat_strength"))
    builder.row(InlineKeyboardButton(text="💥 Высокоинтенсивные", callback_data="cat_hiit"))
    builder.row(InlineKeyboardButton(text="📊 Мой прогресс", callback_data="workout_progress"))
    builder.row(InlineKeyboardButton(text="🔙 Назад", callback_data="back_to_menu"))
    return builder.as_markup()


def get_workout_exercise_keyboard(category: str):
    """Клавиатура выбора упражнения в категории."""
    from database import WORKOUTS
    builder = InlineKeyboardBuilder()
    for code, info in WORKOUTS.items():
        if info.get("category") == category:
            builder.row(InlineKeyboardButton(
                text=f"{info['emoji']} {info['name']}",
                callback_data=f"ex_{code}"
            ))
    builder.row(InlineKeyboardButton(text="🔙 Назад", callback_data="workouts_menu"))
    return builder.as_markup()


def get_session_management_keyboard():
    """Клавиатура управления текущей сессией тренировки."""
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="➕ Ещё упражнение", callback_data="session_add_exercise"))
    builder.row(InlineKeyboardButton(text="✅ Завершить тренировку", callback_data="session_finish"))
    builder.row(InlineKeyboardButton(text="❌ Отменить тренировку", callback_data="session_cancel"))
    return builder.as_markup()


# --- ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ ---

def make_progress_bar(current: float, target: float, length: int = 12) -> str:
    if target <= 0:
        return "░" * length
    ratio = min(current / target, 1.0)
    filled = int(ratio * length)
    return "█" * filled + "░" * (length - filled)


def format_daily_summary(totals: dict, goals: dict = None, calories_burned: float = 0) -> str:
    """Форматирует дневную сводку с учётом сожжённых калорий."""
    if goals is None:
        goals = DAILY_GOALS

    lines = ["📊 <b>Отчет за сегодня</b>\n"]

    if totals["meal_count"] == 0 and calories_burned == 0:
        lines.append("Пока нет записей за сегодня.\n")
        lines.append("💡 Нажмите '🍽️ Оценить блюдо' или '💪 Тренировки', чтобы начать учёт.")
        return "\n".join(lines)

    if totals["meal_count"] > 0:
        lines.append(f"🍽️ Приёмов пищи: <b>{totals['meal_count']}</b>\n")

    net_calories = totals["calories"] - calories_burned

    metrics = [
        ("🔥 Калории", totals["calories"], goals["calories"], "ккал"),
        ("🥩 Белки", totals["proteins"], goals["proteins"], "г"),
        ("🧈 Жиры", totals["fats"], goals["fats"], "г"),
        ("🍞 Углеводы", totals["carbs"], goals["carbs"], "г"),
    ]

    for name, current, target, unit in metrics:
        bar = make_progress_bar(current, target)
        pct = int(current / target * 100) if target else 0
        warn = " ⚠️" if current > target else ""
        lines.append(f"{name}: {current}/{target} {unit} {bar} {pct}%{warn}")

    if calories_burned > 0:
        lines.append(f"\n🔥 Сожжено на тренировках: <b>{calories_burned} ккал</b>")
        lines.append(f"📉 Чистые калории: <b>{net_calories} ккал</b>")

    total_macros = totals["proteins"] + totals["fats"] + totals["carbs"]
    if total_macros > 0:
        p_pct = int(totals["proteins"] / total_macros * 100)
        f_pct = int(totals["fats"] / total_macros * 100)
        c_pct = 100 - p_pct - f_pct
        lines.append(f"\n<b>Баланс БЖУ:</b> 🥩{p_pct}% | 🧈{f_pct}% | 🍞{c_pct}%")

    return "\n".join(lines)


def format_meal_result(result: dict) -> str:
    dishes = result.get("dishes", [])
    total = result.get("total", {})
    vitamins = result.get("vitamins_minerals", "Нет данных")
    glycemic_comment = result.get("glycemic_comment", "")

    text = "🍽️ <b>Анализ блюда</b>\n\n"

    if dishes:
        text += "<b>Состав:</b>\n"
        for dish in dishes:
            gi = dish.get("glycemic_index")
            gi_str = f" (ГИ: {gi})" if gi is not None else ""
            text += f"• {dish.get('name', 'Блюдо')} (~{dish.get('weight_g', '?')}г){gi_str}\n"
        text += "\n"

    text += "<b>📊 Пищевая ценность:</b>\n"
    text += f"🔥 Калории: <b>{total.get('calories', 0)} ккал</b>\n"
    text += f"🥩 Белки: <b>{total.get('proteins', 0)} г</b>\n"
    text += f"🧈 Жиры: <b>{total.get('fats', 0)} г</b>\n"
    text += f"🍞 Углеводы: <b>{total.get('carbs', 0)} г</b>\n\n"

    glycemic_load = total.get("glycemic_load")
    if glycemic_load is not None:
        if glycemic_load <= 10:
            gn_level = "🟢 Низкая"
            gn_desc = "безопасно для диабетиков"
        elif glycemic_load <= 19:
            gn_level = "🟡 Средняя"
            gn_desc = "умеренно"
        else:
            gn_level = "🔴 Высокая"
            gn_desc = "резкий скачок сахара"

        text += "<b>🩸 Гликемическая нагрузка (ГН):</b>\n"
        text += f"{gn_level} — <b>{glycemic_load}</b> ({gn_desc})\n\n"

        if glycemic_comment:
            text += f"💬 {glycemic_comment}\n\n"

    text += f"<b>💊 Витамины и минералы:</b>\n{vitamins}\n\n"
    text += "Подтвердите результат:"

    return text


def is_valid_time(time_str: str) -> bool:
    import re
    return bool(re.match(r"^\d{2}:\d{2}$", time_str))
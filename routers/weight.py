"""Обработчики: учёт веса, прогресс и персональные рекомендации по питанию."""

import logging
from datetime import datetime
from aiogram import Router, F, types
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import InlineKeyboardButton
from aiogram.utils.keyboard import InlineKeyboardBuilder

from database import (
    get_user_profile, save_weight, get_weight_history, get_latest_weight,
    log_user_action,
)
from routers.common import (
    WeightInputState, get_main_menu_keyboard,
)

logger = logging.getLogger(__name__)
router = Router()

GOAL_NAMES = {
    "maintenance": "🟢 Поддержание веса",
    "weight_loss": "🔻 Похудение",
    "weight_gain": "🔺 Набор массы",
    "keto": "🥑 Кето-диета",
    "vegan": "🌱 Веганство",
}

DAY_NAMES = ["Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота", "Воскресенье"]


def _get_weight_keyboard(has_history: bool) -> InlineKeyboardBuilder:
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="⚖️ Ввести новый вес", callback_data="enter_new_weight"))
    builder.row(InlineKeyboardButton(text="💡 Улучшить питание", callback_data="improve_nutrition"))
    if has_history:
        builder.row(InlineKeyboardButton(text="📊 Вся история", callback_data="weight_full_history"))
    builder.row(InlineKeyboardButton(text="🔙 Назад в меню", callback_data="back_to_menu"))
    return builder.as_markup()


def _calculate_forecast(history: list, current_weight: float, target_weight: float, goal_type: str) -> dict:
    if len(history) < 2:
        return {
            "weeks_left": None, "is_on_track": None,
            "message": "📊 Недостаточно данных для прогноза. Взвешивайтесь регулярно!",
        }

    recent = history[:4]
    oldest_weight = recent[-1]["weight"]
    newest_weight = recent[0]["weight"]

    try:
        oldest_date = datetime.fromisoformat(recent[-1]["date"])
        newest_date = datetime.fromisoformat(recent[0]["date"])
        days_diff = (newest_date - oldest_date).days
    except Exception:
        return {
            "weeks_left": None, "is_on_track": None,
            "message": "📊 Недостаточно данных для прогноза.",
        }

    if days_diff <= 0:
        return {
            "weeks_left": None, "is_on_track": None,
            "message": "📊 Недостаточно данных для прогноза. Продолжайте взвешиваться!",
        }

    weeks_diff = days_diff / 7
    weight_change = newest_weight - oldest_weight
    weekly_change = weight_change / weeks_diff

    if goal_type == "weight_loss":
        if weekly_change >= 0:
            return {
                "weeks_left": None, "is_on_track": False,
                "message": f"⚠️ Вес не снижается (среднее {weekly_change:+.2f} кг/нед). Проверьте питание и активность.",
            }
        weight_to_lose = current_weight - target_weight
        if weight_to_lose <= 0:
            return {
                "weeks_left": 0, "is_on_track": True,
                "message": "🎉 <b>Цель достигнута!</b> Поздравляем!",
            }
        weeks_left = weight_to_lose / abs(weekly_change)
        return {
            "weeks_left": round(weeks_left, 1), "is_on_track": True,
            "message": f"💡 При текущем темпе ({weekly_change:+.2f} кг/нед) вы достигнете цели через <b>~{round(weeks_left)} недель</b>.",
        }

    elif goal_type == "weight_gain":
        if weekly_change <= 0:
            return {
                "weeks_left": None, "is_on_track": False,
                "message": f"⚠️ Вес не растёт (среднее {weekly_change:+.2f} кг/нед). Попробуйте увеличить калорийность рациона.",
            }
        weight_to_gain = target_weight - current_weight
        if weight_to_gain <= 0:
            return {
                "weeks_left": 0, "is_on_track": True,
                "message": "🎉 <b>Цель достигнута!</b> Поздравляем!",
            }
        weeks_left = weight_to_gain / weekly_change
        return {
            "weeks_left": round(weeks_left, 1), "is_on_track": True,
            "message": f"💡 При текущем темпе ({weekly_change:+.2f} кг/нед) вы достигнете цели через <b>~{round(weeks_left)} недель</b>.",
        }

    else:
        if abs(weekly_change) < 0.3:
            return {
                "weeks_left": None, "is_on_track": True,
                "message": f"✅ <b>Вес стабилен</b> (среднее {weekly_change:+.2f} кг/нед). Отлично!",
            }
        elif weekly_change > 0:
            return {
                "weeks_left": None, "is_on_track": False,
                "message": f"⚠️ Вес растёт (среднее {weekly_change:+.2f} кг/нед). Для поддержания скорректируйте питание.",
            }
        else:
            return {
                "weeks_left": None, "is_on_track": False,
                "message": f"⚠️ Вес снижается (среднее {weekly_change:+.2f} кг/нед). Для поддержания увеличьте калорийность.",
            }


def _format_weight_progress(history: list, target_weight: float, start_weight: float) -> str:
    if not history:
        return ""

    recent = history[:5]
    recent.reverse()

    lines = ["📈 <b>Динамика веса:</b>"]

    all_weights = [h["weight"] for h in recent]
    min_w = min(all_weights + [target_weight, start_weight])
    max_w = max(all_weights + [target_weight, start_weight])
    weight_range = max_w - min_w

    if weight_range <= 0:
        weight_range = 1

    for h in recent:
        date_short = h["date"][5:].replace("-", ".")
        weight = h["weight"]
        position = int((weight - min_w) / weight_range * 12)
        bar = "░" * position + "█" + "░" * (12 - position)
        lines.append(f"{date_short}: {weight} кг {bar}")

    return "\n".join(lines)


@router.message(Command("weight"))
async def cmd_weight(message: types.Message):
    await _show_weight_screen(message, message.from_user.id)


@router.callback_query(F.data == "my_weight")
async def my_weight_callback(callback: types.CallbackQuery):
    await _show_weight_screen(callback.message, callback.from_user.id)
    await callback.answer()


async def _show_weight_screen(message_or_edit, user_id: int):
    profile = await get_user_profile(user_id)

    if not profile or not profile.get("profile_completed") or not profile.get("target_weight"):
        text = (
            "⚖️ <b>Учёт веса</b>\n\n"
            "Чтобы отслеживать прогресс, нужно сначала заполнить профиль:\n"
            "• Текущий вес\n"
            "• Целевой вес\n"
            "• День еженедельного взвешивания\n\n"
            "Нажмите кнопку ниже, чтобы начать:"
        )
        keyboard = InlineKeyboardBuilder()
        keyboard.row(InlineKeyboardButton(text="🎯 Заполнить профиль", callback_data="start_profile_setup"))
        keyboard.row(InlineKeyboardButton(text="🔙 Назад в меню", callback_data="back_to_menu"))

        if hasattr(message_or_edit, "edit_text"):
            await message_or_edit.edit_text(text, reply_markup=keyboard.as_markup(), parse_mode="HTML")
        else:
            await message_or_edit.answer(text, reply_markup=keyboard.as_markup(), parse_mode="HTML")
        return

    history = await get_weight_history(user_id, limit=10)
    latest = history[0] if history else None
    target_weight = profile["target_weight"]
    start_weight = profile["weight"]
    goal_type = profile["goal_type"]
    goal_name = GOAL_NAMES.get(goal_type, "Неизвестно")

    if not latest:
        text = (
            "⚖️ <b>Учёт веса</b>\n\n"
            f"🎯 Цель: <b>{target_weight} кг</b> ({goal_name})\n"
            f"📊 Стартовый вес: <b>{start_weight} кг</b>\n\n"
            "Вы ещё не вводили свой текущий вес. Давайте начнём!\n\n"
            "💡 Бот будет напоминать вам взвешиваться раз в неделю."
        )
        if hasattr(message_or_edit, "edit_text"):
            await message_or_edit.edit_text(
                text, reply_markup=_get_weight_keyboard(has_history=False), parse_mode="HTML"
            )
        else:
            await message_or_edit.answer(
                text, reply_markup=_get_weight_keyboard(has_history=False), parse_mode="HTML"
            )
        return

    current_weight = latest["weight"]

    progress_text = ""
    if goal_type == "weight_loss":
        total_to_change = start_weight - target_weight
        done = start_weight - current_weight
        remaining = max(target_weight - current_weight, 0)
    elif goal_type == "weight_gain":
        total_to_change = target_weight - start_weight
        done = current_weight - start_weight
        remaining = max(target_weight - current_weight, 0)
    else:
        total_to_change = 0
        done = 0
        remaining = 0

    if total_to_change > 0:
        progress_pct = min(int(done / total_to_change * 100), 100)
        bar = "█" * (progress_pct // 10) + "░" * (10 - progress_pct // 10)
        progress_text = (
            f"📊 Прогресс к цели: {bar} {progress_pct}%\n"
            f"Осталось: <b>{remaining:.1f} кг</b>\n\n"
        )

    change_text = ""
    if len(history) >= 2:
        prev_weight = history[1]["weight"]
        change = current_weight - prev_weight
        arrow = "📉" if change < 0 else ("📈" if change > 0 else "➡️")
        change_text = f"{arrow} Изменение: <b>{change:+.1f} кг</b> (с прошлого взвешивания)\n\n"

    forecast = _calculate_forecast(history, current_weight, target_weight, goal_type)
    forecast_text = forecast["message"] + "\n\n"

    chart_text = _format_weight_progress(history, target_weight, start_weight) + "\n\n"

    text = (
        "⚖️ <b>Ваш прогресс веса</b>\n\n"
        f"📊 Текущий: <b>{current_weight} кг</b>\n"
        f"🎯 Цель: <b>{target_weight} кг</b> ({goal_name})\n"
        f"📉 Стартовый: <b>{start_weight} кг</b>\n\n"
        f"{progress_text}"
        f"{change_text}"
        f"{forecast_text}"
        f"{chart_text}"
    )

    if hasattr(message_or_edit, "edit_text"):
        await message_or_edit.edit_text(
            text, reply_markup=_get_weight_keyboard(has_history=True), parse_mode="HTML"
        )
    else:
        await message_or_edit.answer(
            text, reply_markup=_get_weight_keyboard(has_history=True), parse_mode="HTML"
        )


@router.callback_query(F.data == "enter_new_weight")
async def enter_new_weight(callback: types.CallbackQuery, state: FSMContext):
    await state.set_state(WeightInputState.waiting_for_weight)
    await callback.message.edit_text(
        "⚖️ Введите ваш текущий вес в кг (например, <code>73.5</code>):",
        reply_markup=get_main_menu_keyboard(),
        parse_mode="HTML",
    )
    await callback.answer()


@router.message(WeightInputState.waiting_for_weight)
async def process_weight_input(message: types.Message, state: FSMContext):
    try:
        weight = float(message.text.replace(",", "."))
        if weight < 30 or weight > 300:
            await message.answer("❌ Вес должен быть от 30 до 300 кг. Попробуйте ещё раз.")
            return
    except ValueError:
        await message.answer("❌ Введите число (например, <code>73.5</code>).", parse_mode="HTML")
        return

    user_id = message.from_user.id
    await save_weight(user_id, weight)
    await log_user_action(user_id, "weight_logged")

    from database import award_points
    from routers.points import format_points_notification

    points_notifications = []

    weigh_award = await award_points(user_id, "weekly_weigh_in", 30, "Взвешивание")
    if weigh_award["awarded"]:
        points_notifications.append(format_points_notification(weigh_award))

    history = await get_weight_history(user_id, limit=2)
    if len(history) == 1:
        first_award = await award_points(user_id, "first_weigh_in_bonus", 50, "Первое взвешивание")
        if first_award["awarded"]:
            points_notifications.append(format_points_notification(first_award))

    points_text = "\n".join(points_notifications) if points_notifications else ""

    change_text = ""
    if len(history) >= 2:
        prev_weight = history[1]["weight"]
        change = weight - prev_weight
        arrow = "📉" if change < 0 else ("📈" if change > 0 else "➡️")
        change_text = f"{arrow} Изменение: <b>{change:+.1f} кг</b>\n\n"

    profile = await get_user_profile(user_id)
    target_weight = profile.get("target_weight")
    goal_type = profile.get("goal_type", "maintenance")

    if target_weight:
        forecast = _calculate_forecast(history, weight, target_weight, goal_type)
        forecast_text = forecast["message"]
    else:
        forecast_text = ""

    text = (
        f"✅ <b>Вес записан!</b>\n\n"
        f"📊 Новый вес: <b>{weight} кг</b>\n"
        f"{change_text}"
        f"{forecast_text}"
        f"{points_text}\n"
        f"💡 Продолжайте взвешиваться раз в неделю для точного отслеживания прогресса."
    )

    await state.clear()
    await message.answer(text, reply_markup=get_main_menu_keyboard(), parse_mode="HTML")


@router.callback_query(F.data == "weight_full_history")
async def weight_full_history(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    history = await get_weight_history(user_id, limit=20)

    if not history:
        await callback.message.edit_text("📭 История взвешиваний пуста.")
        await callback.answer()
        return

    lines = ["📊 <b>История взвешиваний</b>\n"]
    for h in history:
        date_short = h["date"][5:].replace("-", ".")
        lines.append(f"• {date_short}: <b>{h['weight']} кг</b>")

    keyboard = InlineKeyboardBuilder()
    keyboard.row(InlineKeyboardButton(text="⚖️ Ввести новый вес", callback_data="enter_new_weight"))
    keyboard.row(InlineKeyboardButton(text="🔙 Назад", callback_data="my_weight"))

    await callback.message.edit_text(
        "\n".join(lines),
        reply_markup=keyboard.as_markup(),
        parse_mode="HTML",
    )
    await callback.answer()


# --- УЛУЧШЕНИЕ ПИТАНИЯ ---

@router.callback_query(F.data == "improve_nutrition")
async def improve_nutrition(callback: types.CallbackQuery):
    """Генерирует персональное меню на завтра."""
    user_id = callback.from_user.id

    profile = await get_user_profile(user_id)
    if not profile or not profile.get("profile_completed"):
        await callback.message.edit_text(
            "💡 <b>Улучшить питание</b>\n\n"
            "Чтобы получить персональные рекомендации, сначала заполните профиль:\n"
            "• Текущий вес, рост, возраст\n"
            "• Цель питания\n\n"
            "Нажмите кнопку ниже, чтобы начать:",
            reply_markup=InlineKeyboardBuilder()
                .row(InlineKeyboardButton(text="🎯 Заполнить профиль", callback_data="start_profile_setup"))
                .row(InlineKeyboardButton(text="🔙 Назад", callback_data="my_weight"))
                .as_markup(),
            parse_mode="HTML",
        )
        await callback.answer()
        return

    from database import get_week_meals_history, calculate_daily_goals, count_menu_generations_today, consume_ai_request
    meals_history = await get_week_meals_history(user_id)

    if len(meals_history) < 3:
        await callback.message.edit_text(
            "💡 <b>Улучшить питание</b>\n\n"
            "Для персональных рекомендаций нужно больше данных о вашем питании.\n\n"
            f"📊 Сейчас в истории: <b>{len(meals_history)}</b> приёмов пищи\n"
            f"📈 Нужно минимум: <b>3</b>\n\n"
            "Продолжайте записывать приёмы пищи через '🍽️ Оценить блюдо', "
            "и я смогу составить для вас персональное меню!",
            reply_markup=InlineKeyboardBuilder()
                .row(InlineKeyboardButton(text="🍽️ Записать блюдо", callback_data="analyze_meal"))
                .row(InlineKeyboardButton(text="🔙 Назад", callback_data="my_weight"))
                .as_markup(),
            parse_mode="HTML",
        )
        await callback.answer()
        return

    # Счётчик использований (для будущих лимитов Premium)
    today_count = await count_menu_generations_today(user_id)

    allowed, _ = await consume_ai_request(user_id)
    if not allowed:
        await callback.answer("⚠️ Лимит ИИ-запросов на сегодня исчерпан (3 в день). Попробуйте завтра.", show_alert=True)
        return

    await callback.message.edit_text(
        "🧠 <b>Анализирую ваше питание...</b>\n\n"
        f"📊 Изучаю историю за неделю ({len(meals_history)} приёмов пищи)\n"
        f"🎯 Учитываю вашу цель\n"
        f"🍽️ Формирую персональное меню\n\n"
        "⏳ Подождите 10-20 секунд...",
        parse_mode="HTML",
    )

    personal_goals = calculate_daily_goals(
        profile["weight"], profile["height"], profile["age"],
        profile["gender"], profile["activity_level"], profile["goal_type"]
    )

    from ai_service import generate_personalized_menu
    menu_data = await generate_personalized_menu(profile, meals_history, personal_goals)

    if not menu_data:
        await callback.message.edit_text(
            "❌ Не удалось сгенерировать меню. Попробуйте ещё раз через минуту.",
            reply_markup=InlineKeyboardBuilder()
                .row(InlineKeyboardButton(text="🔁 Попробовать снова", callback_data="improve_nutrition"))
                .row(InlineKeyboardButton(text="🔙 Назад", callback_data="my_weight"))
                .as_markup(),
        )
        await callback.answer()
        return

    # Логируем использование (для будущих лимитов)
    from database import add_points
    await add_points(user_id, 0, "menu_generated", "Генерация меню")

    text = _format_menu_response(menu_data, profile)

    await callback.message.edit_text(
        text,
        reply_markup=InlineKeyboardBuilder()
            .row(InlineKeyboardButton(text="🔁 Новое меню", callback_data="improve_nutrition"))
            .row(InlineKeyboardButton(text="🔙 Назад к весу", callback_data="my_weight"))
            .as_markup(),
        parse_mode="HTML",
    )
    await callback.answer()


def _format_menu_response(menu_data: dict, profile: dict) -> str:
    """Форматирует ответ ИИ в красивое сообщение."""
    lines = ["💡 <b>Персональные рекомендации</b>\n"]

    if menu_data.get("analysis"):
        lines.append(f"📊 <b>Анализ вашего питания:</b>\n<i>{menu_data['analysis']}</i>\n")

    lines.append("🍽️ <b>Меню на завтра:</b>\n")

    meal_emojis = {
        "Завтрак": "🌅",
        "Перекус": "🥗",
        "Обед": "🍲",
        "Полдник": "☕",
        "Ужин": "🍽️",
    }

    for meal in menu_data.get("menu", []):
        meal_name = meal.get("meal", "Приём пищи")
        emoji = meal_emojis.get(meal_name, "🍽️")
        time = meal.get("time", "")

        lines.append(f"<b>{emoji} {meal_name} ({time})</b>")

        for dish in meal.get("dishes", []):
            lines.append(f"  • {dish}")

        lines.append(
            f"  📊 {meal.get('calories', 0)} ккал | "
            f"Б:{meal.get('proteins', 0)} | "
            f"Ж:{meal.get('fats', 0)} | "
            f"У:{meal.get('carbs', 0)}\n"
        )

    total = menu_data.get("total", {})
    if total:
        lines.append(
            f"<b>📊 Итого за день:</b>\n"
            f"🔥 {total.get('calories', 0)} ккал | "
            f"🥩 Б:{total.get('proteins', 0)} | "
            f"🧈 Ж:{total.get('fats', 0)} | "
            f"🍞 У:{total.get('carbs', 0)}\n"
        )

    if menu_data.get("tip"):
        lines.append(f"💡 <b>Совет:</b>\n<i>{menu_data['tip']}</i>")

    return "\n".join(lines)


# --- ЗАГЛУШКА ДЛЯ МАГАЗИНА ---

@router.callback_query(F.data == "shop_stub")
async def shop_stub(callback: types.CallbackQuery):
    await callback.message.edit_text(
        "🏆 <b>Магазин призов</b>\n\n"
        "🚧 Магазин скоро откроется!\n\n"
        "<b>Будущие призы:</b>\n"
        "• 🎨 Протеин — 500 баллов\n"
        "• 📊 Набор витаминов — 2000 баллов\n"
        "• 💎 Premium на 3 месяца — 5000 баллов\n"
        "• 🎁 Консультация нутрициолога — 10000 баллов\n"
        "• 🏆 Эксклюзивный подарок iPhone 18 — 25000 баллов (разыгрывается)\n\n"
        "💡 Копите баллы, чтобы первыми получить призы!",
        reply_markup=InlineKeyboardBuilder()
            .add(InlineKeyboardButton(text="🔙 Назад", callback_data="all_commands"))
            .as_markup(),
        parse_mode="HTML",
    )
    await callback.answer()


# --- ПОДМЕНЮ "ВСЕ КОМАНДЫ" ---

@router.callback_query(F.data == "all_commands")
async def all_commands(callback: types.CallbackQuery):
    from routers.common import get_all_commands_keyboard
    await callback.message.edit_text(
        "📋 <b>Все действия бота</b>\n\n"
        "Выберите, что хотите сделать:",
        reply_markup=get_all_commands_keyboard(),
        parse_mode="HTML",
    )
    await callback.answer()
"""Обработчики: дневной рацион и недельный отчёт."""

import logging
from aiogram import Router, F, types
from aiogram.filters import Command

from database import (
    get_today_totals, get_week_stats, get_weekly_top_dishes,
    log_user_action, get_user_profile, calculate_daily_goals,
    get_calories_burned_today,
)
from routers.common import (
    DAILY_GOALS,
    get_main_menu_keyboard,
    make_progress_bar, format_daily_summary,
)

logger = logging.getLogger(__name__)
router = Router()


async def _get_personal_goals(user_id: int) -> dict:
    """Возвращает персональные цели пользователя или стандартные."""
    profile = await get_user_profile(user_id)
    if profile and profile.get("profile_completed"):
        return calculate_daily_goals(
            profile["weight"], profile["height"], profile["age"],
            profile["gender"], profile["activity_level"], profile["goal_type"]
        )
    return DAILY_GOALS


@router.callback_query(F.data == "today_meals")
async def show_today_meals_callback(callback: types.CallbackQuery):
    await log_user_action(callback.from_user.id, "today_view")
    totals = await get_today_totals(callback.from_user.id)
    personal_goals = await _get_personal_goals(callback.from_user.id)
    calories_burned = await get_calories_burned_today(callback.from_user.id)
    text = format_daily_summary(totals, personal_goals, calories_burned)
    await callback.message.edit_text(text, reply_markup=get_main_menu_keyboard(), parse_mode="HTML")
    await callback.answer()


@router.message(Command("today"))
async def cmd_today(message: types.Message):
    await log_user_action(message.from_user.id, "today_view")
    totals = await get_today_totals(message.from_user.id)
    personal_goals = await _get_personal_goals(message.from_user.id)
    calories_burned = await get_calories_burned_today(message.from_user.id)
    text = format_daily_summary(totals, personal_goals, calories_burned)
    await message.answer(text, reply_markup=get_main_menu_keyboard(), parse_mode="HTML")


@router.callback_query(F.data == "week_report")
async def show_week_report_callback(callback: types.CallbackQuery):
    await log_user_action(callback.from_user.id, "week_view")
    await _send_week_report(callback.message, callback.from_user.id)
    await callback.answer()


@router.message(Command("week"))
async def cmd_week(message: types.Message):
    await log_user_action(message.from_user.id, "week_view")
    await _send_week_report(message, message.from_user.id)


async def _send_week_report(message_or_edit, user_id: int):
    week_stats = await get_week_stats(user_id)
    top_dishes = await get_weekly_top_dishes(user_id)
    personal_goals = await _get_personal_goals(user_id)
    profile = await get_user_profile(user_id)

    if week_stats["total_days"] == 0:
        text = (
            "📅 <b>Отчёт за неделю</b>\n\n"
            "Пока нет данных за последние 7 дней.\n\n"
            "💡 Начните учёт, нажав '🍽️ Оценить блюдо'."
        )
    else:
        lines = ["📅 <b>Отчёт за неделю</b>\n"]
        lines.append(f"🍽️ Дней с записями: <b>{week_stats['total_days']}</b>\n")

        lines.append("<b>Среднее в день:</b>")
        lines.append(f"🔥 Калории: <b>{week_stats['avg_calories']} ккал</b>")
        lines.append(f"🥩 Белки: <b>{week_stats['avg_proteins']} г</b>")
        lines.append(f"🧈 Жиры: <b>{week_stats['avg_fats']} г</b>")
        lines.append(f"🍞 Углеводы: <b>{week_stats['avg_carbs']} г</b>\n")

        lines.append("<b>По дням:</b>")
        for day in reversed(week_stats["daily"]):
            bar = make_progress_bar(day["calories"], personal_goals["calories"], length=8)
            date_short = day["date"][5:].replace("-", ".")
            lines.append(f"{date_short}: {day['calories']} ккал {bar}")

        if week_stats["max_calories_day"]:
            max_d = week_stats["max_calories_day"]
            min_d = week_stats["min_calories_day"]
            max_date = max_d["date"][5:].replace("-", ".")
            min_date = min_d["date"][5:].replace("-", ".")
            lines.append(f"\n🏆 Самый калорийный день: {max_date} ({max_d['calories']} ккал)")
            lines.append(f"🌱 Самый лёгкий день: {min_date} ({min_d['calories']} ккал)")

        if top_dishes:
            lines.append("\n<b>🏆 Топ блюд:</b>")
            for i, dish in enumerate(top_dishes, 1):
                times = "раза" if dish["count"] in (2, 3, 4) else "раз"
                lines.append(f"{i}. {dish['name']} — {dish['count']} {times}")

        total_macros = week_stats["avg_proteins"] + week_stats["avg_fats"] + week_stats["avg_carbs"]
        if total_macros > 0:
            p_pct = int(week_stats["avg_proteins"] / total_macros * 100)
            f_pct = int(week_stats["avg_fats"] / total_macros * 100)
            c_pct = 100 - p_pct - f_pct
            lines.append(f"\n<b>Баланс БЖУ (средний):</b> 🥩{p_pct}% | 🧈{f_pct}% | 🍞{c_pct}%")

            if profile and profile.get("profile_completed"):
                goal_type = profile["goal_type"]

                if goal_type == "weight_loss":
                    if week_stats["avg_calories"] > personal_goals["calories"] * 1.1:
                        lines.append("\n💡 <i>Для похудения старайтесь держаться ниже цели по калориям.</i>")
                    if week_stats["avg_proteins"] < personal_goals["proteins"] * 0.8:
                        lines.append("\n💡 <i>Добавьте больше белка — это поможет сохранить мышцы при похудении.</i>")
                elif goal_type == "weight_gain":
                    if week_stats["avg_calories"] < personal_goals["calories"] * 0.9:
                        lines.append("\n💡 <i>Для набора массы нужно есть больше — попробуйте увеличить порции.</i>")
                elif goal_type == "keto":
                    if c_pct > 15:
                        lines.append("\n💡 <i>Для кето-диеты снизьте углеводы — замените на полезные жиры.</i>")
                elif goal_type == "vegan":
                    if p_pct < 15:
                        lines.append("\n💡 <i>Для веганства важно получать достаточно белка — добавьте бобовые, тофу, темпе.</i>")

        text = "\n".join(lines)

    if hasattr(message_or_edit, "edit_text"):
        await message_or_edit.edit_text(text, reply_markup=get_main_menu_keyboard(), parse_mode="HTML")
    else:
        await message_or_edit.answer(text, reply_markup=get_main_menu_keyboard(), parse_mode="HTML")
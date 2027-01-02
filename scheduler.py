"""Фоновые задачи: напоминания о приёмах пищи, взвешивании и проверка серий."""

import logging
import aiosqlite
from datetime import datetime
from zoneinfo import ZoneInfo
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from aiogram.types import InlineKeyboardButton
from aiogram.utils.keyboard import InlineKeyboardBuilder

from config import DB_PATH
from database import (
    get_users_for_reminder, get_users_for_weigh_in, get_latest_weight,
    check_and_update_all_streaks, award_streak_bonus,
)

logger = logging.getLogger(__name__)

scheduler = AsyncIOScheduler(timezone="Europe/Minsk")


def _get_reminder_keyboard() -> InlineKeyboardBuilder:
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="🍽️ Записать приём пищи", callback_data="analyze_meal"))
    return builder.as_markup()


def _get_weigh_in_keyboard() -> InlineKeyboardBuilder:
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="⚖️ Ввести вес", callback_data="enter_new_weight"))
    return builder.as_markup()


async def check_and_send_reminders(bot):
    """Напоминания о приёмах пищи — каждый час."""
    current_hour = datetime.now(ZoneInfo("Europe/Minsk")).strftime("%H")

    for meal_type in ["breakfast", "lunch", "dinner"]:
        try:
            user_ids = await get_users_for_reminder(meal_type, current_hour)
            if user_ids:
                await _send_reminders(bot, user_ids, meal_type)
        except Exception as e:
            logger.error(f"Ошибка при отправке напоминаний о {meal_type}: {e}")


async def check_weigh_in_reminders(bot):
    """Напоминания о взвешивании — каждый день в 9:00 по Минску."""
    now = datetime.now(ZoneInfo("Europe/Minsk"))
    day_of_week = now.weekday()

    try:
        user_ids = await get_users_for_weigh_in(day_of_week)
        if user_ids:
            await _send_weigh_in_reminders(bot, user_ids)
    except Exception as e:
        logger.error(f"Ошибка при отправке напоминаний о взвешивании: {e}")


async def check_daily_streaks():
    """Ежедневная проверка и сброс прерванных серий."""
    try:
        broken = await check_and_update_all_streaks()

        async with aiosqlite.connect(DB_PATH) as db:
            async with db.execute(
                """SELECT user_id, current_streak FROM user_points 
                   WHERE current_streak > 0 AND last_action_date = date('now', 'localtime')"""
            ) as cursor:
                rows = await cursor.fetchall()

        for user_id, streak in rows:
            if streak in [7, 14, 30, 60, 100, 180, 365]:
                try:
                    result = await award_streak_bonus(user_id, streak)
                    if result["awarded"]:
                        builder = InlineKeyboardBuilder()
                        builder.row(InlineKeyboardButton(
                            text="🎮 Мои достижения", callback_data="achievements_menu"
                        ))
                        # bot недоступен здесь напрямую, используем глобальную переменную
                        from bot import bot as global_bot
                        await global_bot.send_message(
                            user_id,
                            f"🔥 <b>Поздравляем! Серия {streak} дней!</b>\n\n"
                            f"🎁 Вы получили бонус: <b>+{result['points']} баллов</b>\n"
                            f"🏆 Всего баллов: проверьте в 'Мои достижения'",
                            reply_markup=builder.as_markup(),
                            parse_mode="HTML",
                        )
                except Exception as e:
                    logger.warning(f"Ошибка начисления бонуса за серию пользователю {user_id}: {e}")

        logger.info(f"🔥 Ежедневная проверка серий завершена. Прервано: {broken}")
    except Exception as e:
        logger.error(f"Ошибка в check_daily_streaks: {e}", exc_info=True)


async def _send_reminders(bot, user_ids: list, meal_type: str):
    meal_names = {
        "breakfast": "завтрак 🥐",
        "lunch": "обед 🍲",
        "dinner": "ужин 🍽️",
    }
    meal_name = meal_names.get(meal_type, "приём пищи")

    text = (
        f"🔔 <b>Время записать {meal_name}!</b>\n\n"
        f"Не забудьте отметить, что вы съели — это поможет вести точный учёт рациона.\n\n"
        f"Нажмите кнопку ниже, чтобы быстро записать:"
    )

    keyboard = _get_reminder_keyboard()
    sent = 0
    failed = 0

    for user_id in user_ids:
        try:
            await bot.send_message(user_id, text, reply_markup=keyboard, parse_mode="HTML")
            sent += 1
        except Exception as e:
            logger.warning(f"Не удалось отправить напоминание пользователю {user_id}: {e}")
            failed += 1

    logger.info(f"🔔 Напоминания о {meal_type}: отправлено {sent}, ошибок {failed}")


async def _send_weigh_in_reminders(bot, user_ids: list):
    sent = 0
    failed = 0

    for user_id in user_ids:
        try:
            latest = await get_latest_weight(user_id)
            if latest:
                last_weight_text = f"\n📊 Последний вес: <b>{latest['weight']} кг</b> ({latest['date']})"
            else:
                last_weight_text = "\n📊 Вы ещё не вводили вес."

            text = (
                f"⚖️ <b>Время взвеситься!</b>\n\n"
                f"Регулярное взвешивание помогает отслеживать прогресс."
                f"{last_weight_text}\n\n"
                f"Введите текущий вес, нажав кнопку ниже:"
            )

            await bot.send_message(
                user_id,
                text,
                reply_markup=_get_weigh_in_keyboard(),
                parse_mode="HTML",
            )
            sent += 1
        except Exception as e:
            logger.warning(f"Не удалось отправить напоминание о взвешивании пользователю {user_id}: {e}")
            failed += 1

    logger.info(f"⚖️ Напоминания о взвешивании: отправлено {sent}, ошибок {failed}")


def setup_scheduler(bot):
    """Настраивает все фоновые задачи."""
    scheduler.add_job(
        check_and_send_reminders,
        "cron",
        hour="0-23",
        minute=0,
        args=[bot],
        id="meal_reminders",
        replace_existing=True,
    )

    scheduler.add_job(
        check_weigh_in_reminders,
        "cron",
        hour=9,
        minute=0,
        args=[bot],
        id="weigh_in_reminder",
        replace_existing=True,
    )

    scheduler.add_job(
        check_daily_streaks,
        "cron",
        hour=0,
        minute=5,
        id="daily_streaks_check",
        replace_existing=True,
    )

    scheduler.start()
    logger.info("✅ Планировщик запущен: приёмы пищи + взвешивание + проверка серий")
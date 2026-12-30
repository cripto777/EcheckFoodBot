"""Обработчики: админ-команды /stats, /mystats, /quantity."""

import logging
from aiogram import Router, types
from aiogram.filters import Command

from config import ADMIN_ID
from database import (
    get_total_users, get_total_checks, get_top_users, get_user_stats,
    get_user_segments, get_new_users_count, get_last_registered_user,
    get_truly_dead_users, get_user_growth_by_days, get_dau_wau_mau,
    get_actions_stats, get_total_actions, get_users_with_any_actions,
    get_users_with_reminders,
)
from analyzers import MAIN_DB, LEARNED_DB, BAD_INGREDIENTS_DB, E_DB

logger = logging.getLogger(__name__)
router = Router()


@router.message(Command("stats"))
async def admin_stats(message: types.Message):
    if message.from_user.id != ADMIN_ID:
        return
    try:
        total_users = await get_total_users()
        total_checks = await get_total_checks()
        top_users = await get_top_users(10)

        segments = await get_user_segments()
        new_users = await get_new_users_count()
        last_user = await get_last_registered_user()
        truly_dead_users = await get_truly_dead_users(10)
        growth = await get_user_growth_by_days(7)
        dau_wau_mau = await get_dau_wau_mau()

        actions_stats = await get_actions_stats()
        total_actions = await get_total_actions()
        users_with_actions = await get_users_with_any_actions()
        users_with_reminders_count = len(await get_users_with_reminders())

        lines = ["🔧 **Расширенная статистика EcheckFoodBot**\n"]

        lines.append("**📊 Общая информация:**")
        lines.append(f"👥 Всего пользователей: **{total_users}**")
        lines.append(f"📸 Всего проверок этикеток: **{total_checks}**")
        lines.append(f"📚 E-коды: {len(MAIN_DB)} основных + {len(LEARNED_DB)} изученных")
        lines.append(f"🥤 Ингредиенты: {len(BAD_INGREDIENTS_DB)} записей")
        lines.append(f"📊 Всего в базе: {len(E_DB) + len(BAD_INGREDIENTS_DB)} записей")
        lines.append(f"⏰ С напоминаниями: **{users_with_reminders_count}**\n")

        lines.append("**🔥 Активность:**")
        lines.append(f"📅 DAU (сегодня): **{dau_wau_mau['dau']}**")
        lines.append(f"📆 WAU (7 дней): **{dau_wau_mau['wau']}**")
        lines.append(f"🗓️ MAU (30 дней): **{dau_wau_mau['mau']}**\n")

        lines.append("**🎯 Сегментация пользователей:**")
        lines.append(f"🟢 Активные (3 дня): **{segments['active']}**")
        lines.append(f"🟡 Среднеактивные (7 дней): **{segments['medium']}**")
        lines.append(f"🔴 Неактивные (30 дней): **{segments['inactive']}**")
        lines.append(f"⚫ Мёртвые (>30 дней): **{segments['dead']}**\n")

        lines.append("**🆕 Новые пользователи:**")
        lines.append(f"📅 Сегодня: **{new_users['today']}**")
        lines.append(f"📆 За неделю: **{new_users['week']}**")
        lines.append(f"🗓️ За месяц: **{new_users['month']}**\n")

        if last_user:
            display = last_user['first_name'] or last_user['username'] or "ID"
            date_short = last_user['first_seen_at'][:16].replace('T', ' ')
            lines.append(f"**👤 Последний зарегистрированный:** {display} ({date_short})\n")

        if growth:
            lines.append("**📈 Прирост за 7 дней:**")
            for day in growth:
                date_short = day['date'][5:].replace('-', '.')
                bar = "█" * min(day['count'], 20)
                lines.append(f"{date_short}: +{day['count']} {bar}")
            lines.append("")

        lines.append("**📈 Статистика по функциям:**")
        lines.append(f"📸 Проверки этикеток: {actions_stats.get('label_check_success', 0)} ✅ / {actions_stats.get('label_check_fail', 0)} ❌")
        lines.append(f"🍽️ Анализ блюд (фото): {actions_stats.get('meal_photo_success', 0)} ✅ / {actions_stats.get('meal_photo_fail', 0)} ❌")
        lines.append(f"✍️ Анализ блюд (текст): {actions_stats.get('meal_text_success', 0)} ✅ / {actions_stats.get('meal_text_fail', 0)} ❌")
        lines.append(f"✅ Подтверждения блюд: {actions_stats.get('meal_confirm', 0)}")
        lines.append(f"✏️ Уточнения блюд: {actions_stats.get('meal_clarify', 0)}")
        lines.append(f"📊 Просмотры рациона: {actions_stats.get('today_view', 0)}")
        lines.append(f"📅 Просмотры отчёта: {actions_stats.get('week_view', 0)}")
        lines.append(f"⏰ Напоминания вкл: {actions_stats.get('reminders_enabled', 0)}")
        lines.append(f"🔕 Напоминания выкл: {actions_stats.get('reminders_disabled', 0)}")
        lines.append(f"📊 Всего действий: **{total_actions}**")
        lines.append(f"👥 Пользователей с действиями: **{users_with_actions}** / {total_users}\n")

        lines.append("**🏆 Топ-10 активных пользователей:**")
        if top_users:
            for i, row in enumerate(top_users, 1):
                uid, name, username, checks = row
                display = name or username or f"ID {uid}"
                lines.append(f"{i}. {display} — {checks} проверок")
        else:
            lines.append("Пока нет данных.")
        lines.append("")

        if truly_dead_users:
            lines.append(f"**💀 Честно мёртвые (0 действий, топ-{len(truly_dead_users)}):**")
            for user in truly_dead_users:
                display = user['first_name'] or user['username'] or f"ID {user['user_id']}"
                date_short = user['first_seen_at'][:10]
                lines.append(f"• {display} (рег: {date_short})")
        else:
            lines.append("**💀 Честно мёртвых пользователей нет! Все хоть что-то делали.**")

        text = "\n".join(lines)

        if len(text) > 4000:
            part1 = "\n".join(lines[:35])
            await message.answer(part1, parse_mode="Markdown")
            part2 = "\n".join(lines[35:])
            await message.answer(part2, parse_mode="Markdown")
        else:
            await message.answer(text, parse_mode="Markdown")

    except Exception as e:
        logger.error(f"Ошибка в /stats: {e}")
        await message.answer(f"❌ Ошибка: {e}")


@router.message(Command("mystats"))
async def my_stats(message: types.Message):
    user_id = message.from_user.id
    try:
        stats = await get_user_stats(user_id)
        if not stats:
            await message.answer("❌ Нажмите /start для регистрации.")
            return

        text = (
            f"📊 **Ваша статистика**\n\n"
            f"👤 Имя: {stats['first_name'] or 'Не указано'}\n"
            f"🆔 Username: @{stats['username'] or 'не указан'}\n"
            f"📅 Первый запуск: {stats['first_seen_at'][:10]}\n"
            f"🕐 Последняя активность: {stats['last_seen_at'][:10]}\n"
            f"📸 Всего проверок: **{stats['total_checks']}**\n"
            f"💎 Подписка: **{stats['subscription_status']}**\n"
        )
        await message.answer(text, parse_mode="Markdown")
    except Exception as e:
        logger.error(f"Ошибка в /mystats: {e}")
        await message.answer(f"❌ Ошибка: {e}")


@router.message(Command("quantity"))
async def admin_quantity(message: types.Message):
    if message.from_user.id != ADMIN_ID:
        return
    await message.answer(
        f"🔧 **Админ-панель:**\n"
        f"📚 E-коды: {len(MAIN_DB)} основных + {len(LEARNED_DB)} изученных\n"
        f"🥤 Ингредиенты: {len(BAD_INGREDIENTS_DB)} записей\n"
        f"📊 Всего: {len(E_DB) + len(BAD_INGREDIENTS_DB)} записей\n\n"
        f"💡 /stats — полная статистика"
    )
"""Обработчики: /start, /info, главное меню."""

import logging
from aiogram import Router, F, types
from aiogram.filters import CommandStart
from aiogram.fsm.context import FSMContext

from database import upsert_user, get_user_stats, log_user_action
from routers.common import get_main_menu_keyboard, get_reminder_ask_keyboard

logger = logging.getLogger(__name__)
router = Router()


@router.message(CommandStart())
async def cmd_start(message: types.Message, state: FSMContext):
    await state.clear()
    user_id = message.from_user.id
    is_new_user = False

    try:
        stats = await get_user_stats(user_id)
        is_new_user = not stats

        await upsert_user(
            user_id=user_id,
            username=message.from_user.username or "",
            first_name=message.from_user.first_name or "",
        )
        await log_user_action(user_id, "start")
    except Exception as e:
        logger.error(f"Ошибка записи пользователя в БД: {e}")

    await message.answer(
        "👋 Привет! Я **EcheckFoodBot** — ваш персональный нутрициолог и фитнес-трекер.\n\n"
        "📸 **Проверка этикеток** — мгновенный поиск опасных E-добавок и ингредиентов.\n"
        "🍽️ **Анализ блюд** — точный расчёт КБЖУ, витаминов и ГИ по фото или описанию.\n"
        "⚖️ **Учёт веса** — графики прогресса и ИИ-прогноз достижения вашей цели.\n"
        "💪 **Дневник тренировок** — учёт кардио, силовых и HIIT с подсчётом калорий и личных рекордов.\n"
        "🧠 **Персональное меню** — ИИ составит план питания на завтра конкретно под ваши цели.\n"
        "🎮 **Система достижений** — копите баллы, повышайте уровень (10 уровней!) и открывайте награды.\n"
        "⏰ **Умные напоминания** — не дадим пропустить приёмы пищи и еженедельное взвешивание.\n\n"
        "🔒 *Ваши данные хранятся локально и не передаются третьим лицам.*",
        reply_markup=get_main_menu_keyboard(),
        parse_mode="Markdown",
    )

    if is_new_user:
        await message.answer(
            "🔔 **Напоминания о приёмах пищи**\n\n"
            "Хотите, чтобы бот напоминал вам записывать завтрак, обед и ужин?\n\n"
            "Это поможет не пропускать приёмы пищи и вести точный учёт рациона.\n"
            "Вы всегда сможете изменить настройку командой /reminders.",
            reply_markup=get_reminder_ask_keyboard(),
        )


@router.callback_query(F.data == "info")
async def show_info(callback: types.CallbackQuery):
    await log_user_action(callback.from_user.id, "info_view")
    await callback.message.edit_text(
        "ℹ️ **EcheckFoodBot**\n\n"
        "⚠️ **Дисклеймер:** Бот не является медицинской службой или рекомендацией к действию. "
        "Информация носит исключительно ознакомительный, информационный характер. "
        "Все полученные данные требуют дополнительной проверки на достоверность. "
        "Перед изменением рациона проконсультируйтесь с врачом. "
        "Все данные получены из открытых источников.\n\n"
        "🔒 **Конфиденциальность:** Фото обрабатываются в памяти и не сохраняются.",
        reply_markup=get_main_menu_keyboard(),
    )
    await callback.answer()


@router.callback_query(F.data == "back_to_menu")
async def back_to_menu(callback: types.CallbackQuery, state: FSMContext):
    await state.clear()
    await callback.message.edit_text(
        "🏠 Главное меню",
        reply_markup=get_main_menu_keyboard(),
    )
    await callback.answer()
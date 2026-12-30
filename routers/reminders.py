"""Обработчики: напоминания о приёмах пищи."""

import logging
from aiogram import Router, F, types
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext

from database import (
    set_reminders_enabled, get_or_create_reminder,
    update_reminder_time, get_users_with_reminders,
    log_user_action,
)
from routers.common import (
    ReminderSetupState,
    get_main_menu_keyboard,
    get_reminders_menu_keyboard, get_reminder_meal_choice_keyboard,
    is_valid_time,
)

logger = logging.getLogger(__name__)
router = Router()


def _get_reminders_menu_keyboard(is_enabled: bool):
    from aiogram.types import InlineKeyboardButton
    from aiogram.utils.keyboard import InlineKeyboardBuilder
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="⏰ Изменить время", callback_data="remind_change_time"))
    if is_enabled:
        builder.row(InlineKeyboardButton(text="🔕 Отключить напоминания", callback_data="remind_disable"))
    else:
        builder.row(InlineKeyboardButton(text="🔔 Включить напоминания", callback_data="remind_enable"))
    builder.row(InlineKeyboardButton(text="🔙 Назад в меню", callback_data="back_to_menu"))
    return builder.as_markup()


async def _show_reminders_menu(message_or_edit, user_id: int):
    reminder = await get_or_create_reminder(user_id)
    enabled_users = await get_users_with_reminders()
    is_enabled = user_id in enabled_users

    status = "🟢 Включены" if is_enabled else "🔴 Отключены"

    text = (
        f"⏰ <b>Настройки напоминаний</b>\n\n"
        f"Статус: <b>{status}</b>\n\n"
        f"🥐 Завтрак: <b>{reminder['breakfast_time']}</b> {'✅' if reminder['breakfast_enabled'] else '❌'}\n"
        f"🍲 Обед: <b>{reminder['lunch_time']}</b> {'✅' if reminder['lunch_enabled'] else '❌'}\n"
        f"🍽️ Ужин: <b>{reminder['dinner_time']}</b> {'✅' if reminder['dinner_enabled'] else '❌'}\n\n"
        f"💡 Часовой пояс: Европа/Минск (UTC+3)"
    )

    keyboard = _get_reminders_menu_keyboard(is_enabled)

    if hasattr(message_or_edit, "edit_text"):
        await message_or_edit.edit_text(text, reply_markup=keyboard, parse_mode="HTML")
    else:
        await message_or_edit.answer(text, reply_markup=keyboard, parse_mode="HTML")


@router.callback_query(F.data == "remind_yes")
async def remind_yes(callback: types.CallbackQuery, state: FSMContext):
    user_id = callback.from_user.id
    await set_reminders_enabled(user_id, True)
    await get_or_create_reminder(user_id)
    await log_user_action(user_id, "reminders_enabled")

    # --- НАЧИСЛЕНИЕ БАЛЛОВ ---
    from database import award_points
    from routers.points import format_points_notification

    award_result = await award_points(user_id, "reminders_on", 20, "Включение напоминаний")
    bonus_text = format_points_notification(award_result) if award_result["awarded"] else ""
    # --------------------------------

    reminder = await get_or_create_reminder(user_id)
    await callback.message.edit_text(
        f"✅ <b>Напоминания включены!</b>\n\n"
        f"Я буду напоминать вам в следующее время (по Минску):\n"
        f"🥐 Завтрак: <b>{reminder['breakfast_time']}</b>\n"
        f"🍲 Обед: <b>{reminder['lunch_time']}</b>\n"
        f"🍽️ Ужин: <b>{reminder['dinner_time']}</b>\n\n"
        f"{bonus_text}\n"
        f"💡 Изменить время или отключить напоминания — кнопка '⏰ Напоминания' в меню.",
        reply_markup=get_main_menu_keyboard(),
        parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data == "remind_no")
async def remind_no(callback: types.CallbackQuery, state: FSMContext):
    user_id = callback.from_user.id
    await set_reminders_enabled(user_id, False)
    await log_user_action(user_id, "reminders_disabled")

    await callback.message.edit_text(
        "❌ Напоминания отключены.\n\n"
        "Вы всегда можете включить их через кнопку '⏰ Напоминания' в главном меню.",
        reply_markup=get_main_menu_keyboard(),
    )
    await callback.answer()


@router.callback_query(F.data == "reminders_menu")
async def reminders_menu(callback: types.CallbackQuery, state: FSMContext):
    await state.clear()
    await _show_reminders_menu(callback.message, callback.from_user.id)
    await callback.answer()


@router.message(Command("reminders"))
async def cmd_reminders(message: types.Message):
    await _show_reminders_menu(message, message.from_user.id)


@router.callback_query(F.data == "remind_change_time")
async def remind_change_time(callback: types.CallbackQuery, state: FSMContext):
    await callback.message.edit_text(
        "⏰ <b>Изменение времени напоминаний</b>\n\n"
        "Выберите приём пищи, для которого хотите изменить время:",
        reply_markup=get_reminder_meal_choice_keyboard(),
        parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data.startswith("remind_time_"))
async def remind_time_choice(callback: types.CallbackQuery, state: FSMContext):
    meal_type = callback.data.replace("remind_time_", "")
    await state.update_data(editing_meal_type=meal_type)
    await state.set_state(ReminderSetupState.waiting_for_time)

    meal_names = {
        "breakfast": "🥐 завтрака",
        "lunch": "🍲 обеда",
        "dinner": "🍽️ ужина",
    }

    await callback.message.edit_text(
        f"⏰ Введите новое время для {meal_names.get(meal_type, 'приёма пищи')} в формате <b>ЧЧ:ММ</b>.\n\n"
        f"Примеры:\n"
        f"• <code>08:30</code>\n"
        f"• <code>13:00</code>\n"
        f"• <code>19:45</code>\n\n"
        f"💡 Часовой пояс: Европа/Минск (UTC+3)",
        reply_markup=get_main_menu_keyboard(),
        parse_mode="HTML",
    )
    await callback.answer()


@router.message(ReminderSetupState.waiting_for_time)
async def process_new_time(message: types.Message, state: FSMContext):
    data = await state.get_data()
    meal_type = data.get("editing_meal_type")

    if not meal_type:
        await message.answer("❌ Ошибка. Начните заново командой /reminders")
        await state.clear()
        return

    new_time = message.text.strip()
    if not is_valid_time(new_time):
        await message.answer(
            "❌ Неверный формат. Введите время в формате <b>ЧЧ:ММ</b> (например, <code>09:00</code> или <code>13:30</code>).",
            parse_mode="HTML",
        )
        return

    user_id = message.from_user.id
    await update_reminder_time(user_id, meal_type, new_time)
    await log_user_action(user_id, "reminder_time_changed", metadata=f"{meal_type}={new_time}")

    meal_names = {
        "breakfast": "🥐 Завтрак",
        "lunch": "🍲 Обед",
        "dinner": "🍽️ Ужин",
    }

    await state.clear()

    await message.answer(
        f"✅ Время для {meal_names.get(meal_type, 'приёма пищи')} изменено на <b>{new_time}</b>.",
        parse_mode="HTML",
    )
    await _show_reminders_menu(message, user_id)


@router.callback_query(F.data == "remind_enable")
async def remind_enable(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    await set_reminders_enabled(user_id, True)
    await get_or_create_reminder(user_id)
    await log_user_action(user_id, "reminders_enabled")

    await _show_reminders_menu(callback.message, user_id)
    await callback.answer("🔔 Напоминания включены!")


@router.callback_query(F.data == "remind_disable")
async def remind_disable(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    await set_reminders_enabled(user_id, False)
    await log_user_action(user_id, "reminders_disabled")

    await _show_reminders_menu(callback.message, user_id)
    await callback.answer("🔕 Напоминания отключены")
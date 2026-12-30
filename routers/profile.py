"""Обработчики: профиль пользователя и цели."""

import logging
from aiogram import Router, F, types
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import InlineKeyboardButton
from aiogram.utils.keyboard import InlineKeyboardBuilder

from database import (
    get_user_profile, save_user_profile, update_goal_type,
    calculate_daily_goals, log_user_action,
)
from routers.common import (
    ProfileSetupState, ProfileSetupStateExtended, get_main_menu_keyboard,
)

logger = logging.getLogger(__name__)
router = Router()

GOAL_NAMES = {
    "maintenance": "🟢 Поддержание веса",
    "weight_loss": "🔻 Похудение (дефицит)",
    "weight_gain": "🔺 Набор массы (профицит)",
    "keto": "🥑 Кето-диета",
    "vegan": "🌱 Веганство",
}

ACTIVITY_NAMES = {
    "sedentary": "🪑 Сидячий (офис, мало движения)",
    "light": "🚶 Лёгкая (1-3 тренировки/нед)",
    "moderate": "🏃 Умеренная (3-5 тренировок/нед)",
    "active": "🏋️ Высокая (6-7 тренировок/нед)",
    "very_active": "⚡ Очень высокая (спорт + физ. работа)",
}

DAY_NAMES = ["Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота", "Воскресенье"]


def _get_goal_keyboard() -> InlineKeyboardBuilder:
    builder = InlineKeyboardBuilder()
    for goal_type, goal_name in GOAL_NAMES.items():
        builder.row(InlineKeyboardButton(text=goal_name, callback_data=f"goal_{goal_type}"))
    builder.row(InlineKeyboardButton(text="🔙 Назад", callback_data="back_to_menu"))
    return builder.as_markup()


def _get_activity_keyboard() -> InlineKeyboardBuilder:
    builder = InlineKeyboardBuilder()
    for activity_type, activity_name in ACTIVITY_NAMES.items():
        builder.row(InlineKeyboardButton(text=activity_name, callback_data=f"activity_{activity_type}"))
    builder.row(InlineKeyboardButton(text="🔙 Назад", callback_data="back_to_menu"))
    return builder.as_markup()


def _get_gender_keyboard() -> InlineKeyboardBuilder:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(text="👨 Мужской", callback_data="gender_male"),
        InlineKeyboardButton(text="👩 Женский", callback_data="gender_female"),
    )
    builder.row(InlineKeyboardButton(text="🔙 Назад", callback_data="back_to_menu"))
    return builder.as_markup()


def _get_weigh_in_day_keyboard() -> InlineKeyboardBuilder:
    builder = InlineKeyboardBuilder()
    days = [
        ("🟢 Понедельник", "weighin_0"),
        ("🟢 Вторник", "weighin_1"),
        ("🟢 Среда", "weighin_2"),
        ("🟢 Четверг", "weighin_3"),
        ("🟢 Пятница", "weighin_4"),
        ("🟢 Суббота", "weighin_5"),
        ("🟢 Воскресенье", "weighin_6"),
    ]
    for text, data in days:
        builder.row(InlineKeyboardButton(text=text, callback_data=data))
    return builder.as_markup()


def _get_profile_keyboard(has_profile: bool):
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="🎯 Изменить цель", callback_data="change_goal"))
    if has_profile:
        builder.row(InlineKeyboardButton(text="🔄 Настроить заново", callback_data="start_profile_setup"))
    builder.row(InlineKeyboardButton(text="🔙 Назад в меню", callback_data="back_to_menu"))
    return builder.as_markup()


async def _show_profile(message_or_edit, user_id: int):
    profile = await get_user_profile(user_id)

    if not profile or not profile.get("profile_completed"):
        text = (
            "👤 <b>Ваш профиль не настроен</b>\n\n"
            "Давайте настроим ваши персональные цели для точного расчёта КБЖУ.\n\n"
            "Нажмите кнопку ниже, чтобы начать:"
        )
        keyboard_builder = InlineKeyboardBuilder()
        keyboard_builder.row(InlineKeyboardButton(text="🎯 Настроить профиль", callback_data="start_profile_setup"))
        keyboard_builder.row(InlineKeyboardButton(text="🔙 Назад в меню", callback_data="back_to_menu"))
        keyboard = keyboard_builder.as_markup()

        if hasattr(message_or_edit, "edit_text"):
            await message_or_edit.edit_text(text, reply_markup=keyboard, parse_mode="HTML")
        else:
            await message_or_edit.answer(text, reply_markup=keyboard, parse_mode="HTML")
        return

    goals = calculate_daily_goals(
        profile["weight"], profile["height"], profile["age"],
        profile["gender"], profile["activity_level"], profile["goal_type"]
    )

    goal_name = GOAL_NAMES.get(profile["goal_type"], "Неизвестно")
    activity_name = ACTIVITY_NAMES.get(profile["activity_level"], "Неизвестно")
    gender_name = "Мужской" if profile["gender"] == "male" else "Женский"
    weigh_in_day = profile.get("weigh_in_day")
    weigh_in_day_str = DAY_NAMES[weigh_in_day] if weigh_in_day is not None else "не выбран"

    text = (
        f"👤 <b>Ваш профиль</b>\n\n"
        f"⚖️ Вес: <b>{profile['weight']} кг</b>\n"
        f"📏 Рост: <b>{profile['height']} см</b>\n"
        f"🎂 Возраст: <b>{profile['age']} лет</b>\n"
        f"👤 Пол: <b>{gender_name}</b>\n"
        f"🏃 Активность: <b>{activity_name}</b>\n\n"
        f"🎯 Цель: <b>{goal_name}</b>\n"
    )

    if profile.get("target_weight"):
        text += f"🎯 Целевой вес: <b>{profile['target_weight']} кг</b>\n"
    text += f"📅 День взвешивания: <b>{weigh_in_day_str}</b>\n\n"

    text += (
        f"📊 <b>Ваши персональные цели на день:</b>\n"
        f"🔥 Калории: <b>{goals['calories']} ккал</b>\n"
        f"🥩 Белки: <b>{goals['proteins']} г</b>\n"
        f"🧈 Жиры: <b>{goals['fats']} г</b>\n"
        f"🍞 Углеводы: <b>{goals['carbs']} г</b>\n\n"
        f"💡 Изменить цель или параметры — кнопки ниже:"
    )

    keyboard = _get_profile_keyboard(has_profile=True)

    if hasattr(message_or_edit, "edit_text"):
        await message_or_edit.edit_text(text, reply_markup=keyboard, parse_mode="HTML")
    else:
        await message_or_edit.answer(text, reply_markup=keyboard, parse_mode="HTML")


@router.message(Command("profile"))
async def cmd_profile(message: types.Message):
    await _show_profile(message, message.from_user.id)


@router.callback_query(F.data == "profile_menu")
async def profile_menu(callback: types.CallbackQuery):
    await _show_profile(callback.message, callback.from_user.id)
    await callback.answer()


@router.callback_query(F.data == "start_profile_setup")
async def start_profile_setup(callback: types.CallbackQuery, state: FSMContext):
    await state.set_state(ProfileSetupState.asking_weight)
    await callback.message.edit_text(
        "⚖️ <b>Шаг 1/8: Ваш вес</b>\n\n"
        "Введите ваш вес в килограммах (например, <code>70</code> или <code>70.5</code>).",
        reply_markup=get_main_menu_keyboard(),
        parse_mode="HTML",
    )
    await callback.answer()


@router.message(ProfileSetupState.asking_weight)
async def process_weight(message: types.Message, state: FSMContext):
    try:
        weight = float(message.text.replace(",", "."))
        if weight < 30 or weight > 300:
            await message.answer("❌ Вес должен быть от 30 до 300 кг. Попробуйте ещё раз.")
            return

        await state.update_data(weight=weight)
        await state.set_state(ProfileSetupState.asking_height)
        await message.answer(
            "📏 <b>Шаг 2/8: Ваш рост</b>\n\n"
            "Введите ваш рост в сантиметрах (например, <code>175</code>).",
            parse_mode="HTML",
        )
    except ValueError:
        await message.answer("❌ Введите число (например, <code>70</code> или <code>70.5</code>).", parse_mode="HTML")


@router.message(ProfileSetupState.asking_height)
async def process_height(message: types.Message, state: FSMContext):
    try:
        height = float(message.text.replace(",", "."))
        if height < 100 or height > 250:
            await message.answer("❌ Рост должен быть от 100 до 250 см. Попробуйте ещё раз.")
            return

        await state.update_data(height=height)
        await state.set_state(ProfileSetupState.asking_age)
        await message.answer(
            "🎂 <b>Шаг 3/8: Ваш возраст</b>\n\n"
            "Введите ваш возраст в годах (например, <code>25</code>).",
            parse_mode="HTML",
        )
    except ValueError:
        await message.answer("❌ Введите число (например, <code>25</code>).", parse_mode="HTML")


@router.message(ProfileSetupState.asking_age)
async def process_age(message: types.Message, state: FSMContext):
    try:
        age = int(message.text)
        if age < 10 or age > 120:
            await message.answer("❌ Возраст должен быть от 10 до 120 лет. Попробуйте ещё раз.")
            return

        await state.update_data(age=age)
        await state.set_state(ProfileSetupState.asking_gender)
        await message.answer(
            "👤 <b>Шаг 4/8: Ваш пол</b>\n\n"
            "Выберите ваш пол:",
            reply_markup=_get_gender_keyboard(),
            parse_mode="HTML",
        )
    except ValueError:
        await message.answer("❌ Введите целое число (например, <code>25</code>).", parse_mode="HTML")


@router.callback_query(ProfileSetupState.asking_gender, F.data.startswith("gender_"))
async def process_gender(callback: types.CallbackQuery, state: FSMContext):
    gender = callback.data.replace("gender_", "")
    await state.update_data(gender=gender)
    await state.set_state(ProfileSetupState.asking_activity)

    await callback.message.edit_text(
        "🏃 <b>Шаг 5/8: Уровень активности</b>\n\n"
        "Выберите ваш уровень физической активности:",
        reply_markup=_get_activity_keyboard(),
        parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(ProfileSetupState.asking_activity, F.data.startswith("activity_"))
async def process_activity(callback: types.CallbackQuery, state: FSMContext):
    activity_level = callback.data.replace("activity_", "")
    await state.update_data(activity_level=activity_level)
    await state.set_state(ProfileSetupState.asking_goal)

    await callback.message.edit_text(
        "🎯 <b>Шаг 6/8: Ваша цель</b>\n\n"
        "Выберите вашу текущую цель:",
        reply_markup=_get_goal_keyboard(),
        parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(ProfileSetupState.asking_goal, F.data.startswith("goal_"))
async def process_goal(callback: types.CallbackQuery, state: FSMContext):
    goal_type = callback.data.replace("goal_", "")
    await state.update_data(goal_type=goal_type)
    await state.set_state(ProfileSetupStateExtended.asking_target_weight)

    await callback.message.edit_text(
        "🎯 <b>Шаг 7/8: Целевой вес</b>\n\n"
        "Введите ваш целевой вес в кг (например, <code>70</code> или <code>70.5</code>).\n\n"
        "💡 Если ваша цель — поддержание, введите текущий вес.",
        reply_markup=get_main_menu_keyboard(),
        parse_mode="HTML",
    )
    await callback.answer()


@router.message(ProfileSetupStateExtended.asking_target_weight)
async def process_target_weight(message: types.Message, state: FSMContext):
    try:
        target_weight = float(message.text.replace(",", "."))
        if target_weight < 30 or target_weight > 300:
            await message.answer("❌ Вес должен быть от 30 до 300 кг. Попробуйте ещё раз.")
            return

        await state.update_data(target_weight=target_weight)
        await state.set_state(ProfileSetupStateExtended.asking_weigh_in_day)
        await message.answer(
            "📅 <b>Шаг 8/8: День взвешивания</b>\n\n"
            "Выберите день недели, когда вам удобно взвешиваться.\n"
            "Бот будет напоминать вам в этот день в 9:00.",
            reply_markup=_get_weigh_in_day_keyboard(),
            parse_mode="HTML",
        )
    except ValueError:
        await message.answer("❌ Введите число (например, <code>70</code> или <code>70.5</code>).", parse_mode="HTML")


@router.callback_query(ProfileSetupStateExtended.asking_weigh_in_day, F.data.startswith("weighin_"))
async def process_weigh_in_day(callback: types.CallbackQuery, state: FSMContext):
    user_id = callback.from_user.id
    weigh_in_day = int(callback.data.replace("weighin_", ""))

    data = await state.get_data()

    await save_user_profile(
        user_id=user_id,
        weight=data["weight"],
        height=data["height"],
        age=data["age"],
        gender=data["gender"],
        activity_level=data["activity_level"],
        goal_type=data["goal_type"],
        target_weight=data.get("target_weight"),
        weigh_in_day=weigh_in_day,
    )

    await log_user_action(user_id, "profile_completed")

    # --- НАЧИСЛЕНИЕ БАЛЛОВ ЗА ПРОФИЛЬ ---
    from database import award_points
    from routers.points import format_points_notification

    award_result = await award_points(user_id, "profile_completed", 100, "Заполнение профиля")
    profile_bonus_text = ""
    if award_result["awarded"]:
        profile_bonus_text = format_points_notification(award_result)
    # ------------------------------------

    goals = calculate_daily_goals(
        data["weight"], data["height"], data["age"],
        data["gender"], data["activity_level"], data["goal_type"]
    )

    goal_name = GOAL_NAMES.get(data["goal_type"], "Неизвестно")

    await callback.message.edit_text(
        f"✅ <b>Профиль настроен!</b>\n\n"
        f"🎯 Цель: <b>{goal_name}</b>\n"
        f"🎯 Целевой вес: <b>{data.get('target_weight', 'не указан')} кг</b>\n"
        f"📅 День взвешивания: <b>{DAY_NAMES[weigh_in_day]}</b>\n\n"
        f"📊 <b>Ваши персональные цели на день:</b>\n"
        f"🔥 Калории: <b>{goals['calories']} ккал</b>\n"
        f"🥩 Белки: <b>{goals['proteins']} г</b>\n"
        f"🧈 Жиры: <b>{goals['fats']} г</b>\n"
        f"🍞 Углеводы: <b>{goals['carbs']} г</b>\n\n"
        f"{profile_bonus_text}\n"
        f"💡 Теперь вы можете отслеживать прогресс веса через '⚖️ Мой вес'!",
        reply_markup=get_main_menu_keyboard(),
        parse_mode="HTML",
    )

    await state.clear()
    await callback.answer()


@router.callback_query(F.data == "change_goal")
async def change_goal(callback: types.CallbackQuery):
    await callback.message.edit_text(
        "🎯 <b>Изменение цели</b>\n\n"
        "Выберите новую цель:",
        reply_markup=_get_goal_keyboard(),
        parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data.startswith("goal_"))
async def update_goal(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    goal_type = callback.data.replace("goal_", "")

    await update_goal_type(user_id, goal_type)
    await log_user_action(user_id, "goal_changed", metadata=goal_type)

    profile = await get_user_profile(user_id)
    goals = calculate_daily_goals(
        profile["weight"], profile["height"], profile["age"],
        profile["gender"], profile["activity_level"], goal_type
    )

    goal_name = GOAL_NAMES.get(goal_type, "Неизвестно")

    await callback.message.edit_text(
        f"✅ <b>Цель изменена!</b>\n\n"
        f"🎯 Новая цель: <b>{goal_name}</b>\n\n"
        f"📊 <b>Обновлённые цели на день:</b>\n"
        f"🔥 Калории: <b>{goals['calories']} ккал</b>\n"
        f"🥩 Белки: <b>{goals['proteins']} г</b>\n"
        f"🧈 Жиры: <b>{goals['fats']} г</b>\n"
        f"🍞 Углеводы: <b>{goals['carbs']} г</b>",
        reply_markup=get_main_menu_keyboard(),
        parse_mode="HTML",
    )
    await callback.answer()
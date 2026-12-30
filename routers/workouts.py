"""Обработчики: учёт тренировок с комплексным подходом."""

import json
import logging
import uuid
from aiogram import Router, F, types
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import InlineKeyboardButton
from aiogram.utils.keyboard import InlineKeyboardBuilder

from database import (
    save_workout, get_calories_burned_today,
    get_workouts_count_today, get_user_profile,
    calculate_workout_calories, calculate_workout_points,
    WORKOUTS, CATEGORIES, award_points, log_user_action,
    get_exercise_progress, check_and_update_record, ACHIEVEMENTS,
    get_session_summary, get_workout_sessions,
)
from routers.common import (
    WorkoutState, get_main_menu_keyboard,
    get_workout_category_keyboard, get_workout_exercise_keyboard,
    get_session_management_keyboard,
)

logger = logging.getLogger(__name__)
router = Router()

MAX_WORKOUTS_PER_DAY = 5


def _get_workouts_menu_keyboard() -> InlineKeyboardBuilder:
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="🏁 Начать тренировку", callback_data="workout_new"))
    builder.row(InlineKeyboardButton(text="📊 История тренировок", callback_data="workout_history"))
    builder.row(InlineKeyboardButton(text="📊 Мой прогресс", callback_data="workout_progress"))
    builder.row(InlineKeyboardButton(text="🔙 Назад в меню", callback_data="back_to_menu"))
    return builder.as_markup()


# --- ГЛАВНОЕ МЕНЮ ТРЕНИРОВОК ---

@router.message(Command("workout"))
async def cmd_workout(message: types.Message):
    await _show_workouts_screen(message, message.from_user.id)


@router.callback_query(F.data == "workouts_menu")
async def workouts_menu_callback(callback: types.CallbackQuery, state: FSMContext):
    await state.clear()
    await _show_workouts_screen(callback.message, callback.from_user.id)
    await callback.answer()


async def _show_workouts_screen(message_or_edit, user_id: int):
    """Показывает главный экран тренировок."""
    calories_burned = await get_calories_burned_today(user_id)
    sessions = await get_workout_sessions(user_id, limit=5)
    
    lines = ["💪 <b>Тренировки</b>\n"]
    
    if calories_burned > 0:
        lines.append(f"🔥 Сожжено сегодня: <b>{calories_burned} ккал</b>\n")
    
    if sessions:
        lines.append("<b>Последние тренировки:</b>")
        for session in sessions:
            date_short = session["date"][5:].replace("-", ".")
            duration = session["total_duration"]
            calories = session["total_calories"]
            count = session["exercises_count"]
            
            # Собираем краткое описание упражнений
            exercise_names = []
            for ex in session["exercises"][:3]:  # Показываем максимум 3
                info = WORKOUTS.get(ex["workout_type"], {})
                emoji = info.get("emoji", "💪")
                name = info.get("name", ex["workout_type"])
                exercise_names.append(f"{emoji}{name}")
            
            exercises_str = ", ".join(exercise_names)
            if count > 3:
                exercises_str += f" +{count-3}"
            
            lines.append(f"• {date_short}: {exercises_str} — {duration} мин / {calories} ккал")
    else:
        lines.append("📅 Тренировок пока нет.\n")
        lines.append("💡 Нажмите кнопку ниже, чтобы начать тренировку.")
    
    text = "\n".join(lines)
    
    if hasattr(message_or_edit, "edit_text"):
        await message_or_edit.edit_text(
            text, reply_markup=_get_workouts_menu_keyboard(), parse_mode="HTML"
        )
    else:
        await message_or_edit.answer(
            text, reply_markup=_get_workouts_menu_keyboard(), parse_mode="HTML"
        )


# --- НАЧАЛО ТРЕНИРОВКИ ---

@router.callback_query(F.data == "workout_new")
async def workout_new(callback: types.CallbackQuery, state: FSMContext):
    user_id = callback.from_user.id
    count_today = await get_workouts_count_today(user_id)
    
    if count_today >= MAX_WORKOUTS_PER_DAY:
        await callback.message.edit_text(
            f"⚠️ Вы уже записали {MAX_WORKOUTS_PER_DAY} тренировок за сегодня.\n\n"
            "Это максимум для защиты от накрутки. Возвращайтесь завтра!",
            reply_markup=InlineKeyboardBuilder()
                .add(InlineKeyboardButton(text="🔙 Назад", callback_data="workouts_menu"))
                .as_markup(),
        )
        await callback.answer()
        return
    
    # Создаём новую сессию
    session_id = str(uuid.uuid4())
    await state.update_data(session_id=session_id, exercises=[])
    
    await state.set_state(WorkoutState.choosing_category)
    await callback.message.edit_text(
        "🏁 <b>Новая тренировка</b>\n\n"
        "Добавляйте упражнения одно за другим. Когда закончите — завершите тренировку.\n\n"
        "Выберите категорию первого упражнения:",
        reply_markup=get_workout_category_keyboard(),
        parse_mode="HTML",
    )
    await callback.answer()


# --- ВЫБОР КАТЕГОРИИ ---

@router.callback_query(WorkoutState.choosing_category, F.data.startswith("cat_"))
async def category_chosen(callback: types.CallbackQuery, state: FSMContext):
    category = callback.data.replace("cat_", "")
    if category not in CATEGORIES:
        await callback.answer("❌ Неизвестная категория")
        return
    
    await state.update_data(category=category)
    await state.set_state(WorkoutState.choosing_exercise)
    
    cat_info = CATEGORIES[category]
    await callback.message.edit_text(
        f"{cat_info['emoji']} <b>{cat_info['name']}</b>\n\n"
        "Выберите упражнение:",
        reply_markup=get_workout_exercise_keyboard(category),
        parse_mode="HTML",
    )
    await callback.answer()


# --- ВЫБОР УПРАЖНЕНИЯ ---

@router.callback_query(WorkoutState.choosing_exercise, F.data.startswith("ex_"))
async def exercise_chosen(callback: types.CallbackQuery, state: FSMContext):
    exercise_type = callback.data.replace("ex_", "")
    if exercise_type not in WORKOUTS:
        await callback.answer("❌ Неизвестное упражнение")
        return
    
    workout = WORKOUTS[exercise_type]
    await state.update_data(exercise_type=exercise_type)
    
    input_type = workout.get("input_type")
    
    if input_type == "distance_time":
        unit = workout.get("distance_unit", "km")
        await state.set_state(WorkoutState.input_distance)
        await callback.message.edit_text(
            f"{workout['emoji']} <b>{workout['name']}</b>\n\n"
            f"Введите расстояние в <b>{unit}</b> (например, <code>5.5</code>):",
            reply_markup=get_main_menu_keyboard(),
            parse_mode="HTML",
        )
    
    elif input_type == "sets_reps":
        await state.set_state(WorkoutState.input_sets)
        await callback.message.edit_text(
            f"{workout['emoji']} <b>{workout['name']}</b>\n\n"
            "Введите количество подходов (например, <code>4</code>):",
            reply_markup=get_main_menu_keyboard(),
            parse_mode="HTML",
        )
    
    elif input_type == "duration":
        await state.set_state(WorkoutState.input_plank_time)
        await callback.message.edit_text(
            f"{workout['emoji']} <b>{workout['name']}</b>\n\n"
            "Введите время в минутах (например, <code>2</code> или <code>0.5</code> для 30 сек):",
            reply_markup=get_main_menu_keyboard(),
            parse_mode="HTML",
        )
    
    await callback.answer()


# --- ВВОД РАССТОЯНИЯ (КАРДИО) ---

@router.message(WorkoutState.input_distance)
async def process_distance(message: types.Message, state: FSMContext):
    try:
        distance = float(message.text.replace(",", "."))
        if distance <= 0 or distance > 1000:
            await message.answer("❌ Расстояние должно быть больше 0. Попробуйте ещё раз.")
            return
    except ValueError:
        await message.answer("❌ Введите число (например, <code>5.5</code>).", parse_mode="HTML")
        return
    
    data = await state.get_data()
    exercise_type = data.get("exercise_type")
    workout = WORKOUTS.get(exercise_type, {})
    unit = workout.get("distance_unit", "km")
    
    if unit == "km":
        await state.update_data(distance_km=distance)
    else:
        await state.update_data(distance_m=int(distance))
    
    await state.set_state(WorkoutState.input_duration)
    await message.answer(
        "⏱️ Введите длительность в минутах (например, <code>30</code>):",
        parse_mode="HTML",
    )


# --- ВВОД ДЛИТЕЛЬНОСТИ (КАРДИО) ---

@router.message(WorkoutState.input_duration)
async def process_duration_cardio(message: types.Message, state: FSMContext):
    try:
        duration = int(message.text)
        if duration < 1 or duration > 600:
            await message.answer("❌ Длительность должна быть от 1 до 600 минут.")
            return
    except ValueError:
        await message.answer("❌ Введите целое число (например, <code>30</code>).", parse_mode="HTML")
        return
    
    await state.update_data(duration_minutes=duration)
    await _add_exercise_to_session(message, state)


# --- ВВОД ПОДХОДОВ (СИЛОВЫЕ) ---

@router.message(WorkoutState.input_sets)
async def process_sets(message: types.Message, state: FSMContext):
    try:
        sets = int(message.text)
        if sets < 1 or sets > 20:
            await message.answer("❌ Количество подходов от 1 до 20.")
            return
    except ValueError:
        await message.answer("❌ Введите целое число (например, <code>4</code>).", parse_mode="HTML")
        return
    
    await state.update_data(sets=sets)
    await state.set_state(WorkoutState.input_reps)
    await message.answer(
        f"Введите количество повторений в каждом подходе через запятую.\n\n"
        f"<b>Пример:</b> для {sets} подходов введите: <code>10,8,6,5</code>\n\n"
        f"Если во всех подходах одинаковое число — можно одно: <code>10</code>",
        parse_mode="HTML",
    )


# --- ВВОД ПОВТОРЕНИЙ (СИЛОВЫЕ) ---

@router.message(WorkoutState.input_reps)
async def process_reps(message: types.Message, state: FSMContext):
    data = await state.get_data()
    sets = data.get("sets", 1)
    
    try:
        text = message.text.strip()
        if "," not in text and "." not in text:
            reps_value = int(text)
            reps_list = [reps_value] * sets
        else:
            reps_list = [int(x.strip()) for x in text.split(",")]
        
        if len(reps_list) != sets:
            await message.answer(
                f"❌ Вы указали {len(reps_list)} значений, а подходов {sets}. "
                f"Введите ровно {sets} чисел через запятую."
            )
            return
        
        if any(r < 0 or r > 200 for r in reps_list):
            await message.answer("❌ Количество повторений должно быть от 0 до 200.")
            return
    
    except ValueError:
        await message.answer("❌ Введите числа через запятую (например, <code>10,8,6,5</code>).", parse_mode="HTML")
        return
    
    await state.update_data(reps_list=reps_list)
    
    await state.set_state(WorkoutState.input_duration)
    await message.answer(
        "⏱️ Примерная длительность этого упражнения в минутах (включая отдых):",
        parse_mode="HTML",
    )


# --- ВВОД ВРЕМЕНИ ПЛАНКИ ---

@router.message(WorkoutState.input_plank_time)
async def process_plank_time(message: types.Message, state: FSMContext):
    try:
        duration = float(message.text.replace(",", "."))
        if duration <= 0 or duration > 60:
            await message.answer("❌ Время должно быть от 0 до 60 минут.")
            return
        duration_minutes = max(1, int(duration)) if duration >= 1 else 1
    except ValueError:
        await message.answer("❌ Введите число (например, <code>2</code> или <code>0.5</code>).", parse_mode="HTML")
        return
    
    await state.update_data(duration_minutes=duration_minutes)
    await _add_exercise_to_session(message, state)


# --- ДОБАВЛЕНИЕ УПРАЖНЕНИЯ В СЕССИЮ ---

async def _add_exercise_to_session(message: types.Message, state: FSMContext):
    """Добавляет упражнение в текущую сессию и показывает сводку."""
    user_id = message.from_user.id
    data = await state.get_data()
    
    session_id = data.get("session_id")
    exercise_type = data.get("exercise_type")
    duration_minutes = data.get("duration_minutes", 0)
    distance_km = data.get("distance_km")
    distance_m = data.get("distance_m")
    sets = data.get("sets")
    reps_list = data.get("reps_list")
    
    workout = WORKOUTS.get(exercise_type, {})
    
    # Получаем вес пользователя
    profile = await get_user_profile(user_id)
    weight_kg = profile["weight"] if profile and profile.get("weight") else 70.0
    
    # Считаем повторения
    total_reps = sum(reps_list) if reps_list else None
    reps_json = json.dumps(reps_list) if reps_list else None
    
    # Рассчитываем калории
    calories_burned = calculate_workout_calories(
        exercise_type, duration_minutes, weight_kg,
        distance_km=distance_km, total_reps=total_reps
    )
    
    # Сохраняем упражнение
    await save_workout(
        user_id=user_id,
        exercise_type=exercise_type,
        duration_minutes=duration_minutes,
        calories_burned=calories_burned,
        session_id=session_id,
        distance_km=distance_km,
        distance_m=distance_m,
        sets=sets,
        reps_json=reps_json,
        total_reps=total_reps,
    )
    
    await log_user_action(user_id, "workout_logged", metadata=f"{exercise_type}:{duration_minutes}")
    
    # Получаем сводку сессии
    session_summary = await get_session_summary(session_id)
    
    # Формируем сообщение
    lines = [f"✅ <b>Добавлено:</b> {workout.get('emoji', '💪')} {workout.get('name', exercise_type)}\n"]
    
    # Детали упражнения
    if distance_km:
        lines.append(f"📏 {distance_km} км / {duration_minutes} мин / {calories_burned} ккал")
    elif distance_m:
        lines.append(f"📏 {distance_m} м / {duration_minutes} мин / {calories_burned} ккал")
    elif reps_list:
        lines.append(f"📊 {sets} подх. / {total_reps} повт. / {calories_burned} ккал")
    else:
        lines.append(f"⏱️ {duration_minutes} мин / {calories_burned} ккал")
    
    # Сводка сессии
    lines.append(f"\n<b>🏋️ Текущая тренировка ({session_summary['total_duration']} мин):</b>")
    for i, ex in enumerate(session_summary["exercises"], 1):
        ex_info = WORKOUTS.get(ex["workout_type"], {})
        ex_emoji = ex_info.get("emoji", "💪")
        ex_name = ex_info.get("name", ex["workout_type"])
        
        if ex.get("distance_km"):
            ex_details = f"{ex['distance_km']} км / {ex['duration_minutes']} мин"
        elif ex.get("distance_m"):
            ex_details = f"{ex['distance_m']} м / {ex['duration_minutes']} мин"
        elif ex.get("total_reps"):
            ex_details = f"{ex['sets']}×{ex['total_reps']} повт."
        else:
            ex_details = f"{ex['duration_minutes']} мин"
        
        lines.append(f"{i}. {ex_emoji} {ex_name} — {ex_details}")
    
    lines.append(f"\n🔥 Всего сожжено: <b>{session_summary['total_calories']} ккал</b>")
    
    text = "\n".join(lines)
    
    # Очищаем данные упражнения, но оставляем session_id
    await state.update_data(
        exercise_type=None,
        duration_minutes=None,
        distance_km=None,
        distance_m=None,
        sets=None,
        reps_list=None,
    )
    
    await state.set_state(WorkoutState.review_session)
    await message.answer(
        text,
        reply_markup=get_session_management_keyboard(),
        parse_mode="HTML",
    )


# --- УПРАВЛЕНИЕ СЕССИЕЙ ---

@router.callback_query(WorkoutState.review_session, F.data == "session_add_exercise")
async def session_add_exercise(callback: types.CallbackQuery, state: FSMContext):
    """Добавить ещё упражнение в текущую сессию."""
    await state.set_state(WorkoutState.choosing_category)
    await callback.message.edit_text(
        "Выберите категорию следующего упражнения:",
        reply_markup=get_workout_category_keyboard(),
        parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(WorkoutState.review_session, F.data == "session_finish")
async def session_finish(callback: types.CallbackQuery, state: FSMContext):
    """Завершить тренировку."""
    user_id = callback.from_user.id
    data = await state.get_data()
    session_id = data.get("session_id")
    
    # Получаем сводку сессии
    session_summary = await get_session_summary(session_id)
    
    # Начисляем баллы
    total_points = 0
    for ex in session_summary["exercises"]:
        points = calculate_workout_points(ex["workout_type"], ex["duration_minutes"])
        award_result = await award_points(
            user_id, "workout_logged", points,
            f"Тренировка: {WORKOUTS.get(ex['workout_type'], {}).get('name', ex['workout_type'])}"
        )
        total_points += award_result.get("points", 0)
    
    # Бонус за комплекс (3+ упражнения)
    bonus_points = 0
    if session_summary["exercises_count"] >= 3:
        bonus_points = 10
        await award_points(user_id, "workout_complex", bonus_points, 
                          f"Комплекс из {session_summary['exercises_count']} упражнений")
    
    # Формируем итоговое сообщение
    lines = [
        f"✅ <b>Тренировка завершена!</b>\n",
        f"📊 Упражнений: <b>{session_summary['exercises_count']}</b>",
        f"⏱️ Длительность: <b>{session_summary['total_duration']} мин</b>",
        f"🔥 Сожжено: <b>{session_summary['total_calories']} ккал</b>",
    ]
    
    if bonus_points:
        lines.append(f"\n🎁 Бонус за комплекс: <b>+{bonus_points} баллов</b>")
    
    lines.append(f"\n🎉 <b>+{total_points} баллов!</b>")
    
    # Получаем текущий баланс
    from database import get_or_create_points
    points_data = await get_or_create_points(user_id)
    lines.append(f"💰 Баланс: <b>{points_data['total_points']} 🪙</b>")
    
    text = "\n".join(lines)
    
    await state.clear()
    await callback.message.edit_text(
        text,
        reply_markup=InlineKeyboardBuilder()
            .row(InlineKeyboardButton(text="🏁 Новая тренировка", callback_data="workout_new"))
            .row(InlineKeyboardButton(text="🔙 К тренировкам", callback_data="workouts_menu"))
            .as_markup(),
        parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(WorkoutState.review_session, F.data == "session_cancel")
async def session_cancel(callback: types.CallbackQuery, state: FSMContext):
    """Отменить тренировку."""
    await state.clear()
    await callback.message.edit_text(
        "❌ Тренировка отменена.",
        reply_markup=InlineKeyboardBuilder()
            .add(InlineKeyboardButton(text="🔙 Назад", callback_data="workouts_menu"))
            .as_markup(),
    )
    await callback.answer()


# --- ПРОГРЕСС ПО УПРАЖНЕНИЮ ---

@router.callback_query(F.data == "workout_progress")
async def workout_progress_menu(callback: types.CallbackQuery, state: FSMContext):
    """Показывает меню выбора упражнения для просмотра прогресса."""
    await state.clear()
    builder = InlineKeyboardBuilder()
    for code, info in WORKOUTS.items():
        builder.row(InlineKeyboardButton(
            text=f"{info['emoji']} {info['name']}",
            callback_data=f"progress_{code}"
        ))
    builder.row(InlineKeyboardButton(text="🔙 Назад", callback_data="workouts_menu"))
    
    await callback.message.edit_text(
        "📊 <b>Ваш прогресс</b>\n\n"
        "Выберите упражнение:",
        reply_markup=builder.as_markup(),
        parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data.startswith("progress_"))
async def show_exercise_progress(callback: types.CallbackQuery):
    """Показывает детальный прогресс по упражнению."""
    user_id = callback.from_user.id
    exercise_type = callback.data.replace("progress_", "")
    workout = WORKOUTS.get(exercise_type)
    
    if not workout:
        await callback.answer("❌ Упражнение не найдено")
        return
    
    progress = await get_exercise_progress(user_id, exercise_type)
    record = progress.get("record", {})
    
    lines = [
        f"{workout['emoji']} <b>Прогресс: {workout['name']}</b>\n",
        f"📊 Всего тренировок: <b>{progress['total_workouts']}</b>",
        f"⏱️ Общее время: <b>{progress['total_minutes']} мин</b>",
        f"🔥 Сожжено всего: <b>{progress['total_calories']} ккал</b>",
    ]
    
    lines.append(f"\n📅 За неделю: <b>{record.get('week_workouts', 0)}</b> трен. / <b>{record.get('week_minutes', 0)}</b> мин")
    
    lines.append("\n<b>🏆 Рекорды:</b>")
    
    if exercise_type in ["walking", "running", "cycling"]:
        max_dist = record.get("max_distance_km")
        max_speed = record.get("max_speed_kmh")
        lines.append(f"• Лучшая дистанция: <b>{max_dist or '—'} км</b>")
        if max_speed:
            lines.append(f"• Лучшая скорость: <b>{max_speed} км/ч</b>")
    elif exercise_type == "swimming":
        max_dist = record.get("max_distance_m")
        lines.append(f"• Лучшая дистанция: <b>{max_dist or '—'} м</b>")
    elif exercise_type in ["pullups", "dips", "pushups", "squats", "crunches", "burpees"]:
        max_reps = record.get("max_reps_in_set")
        max_total = record.get("max_total_reps")
        lines.append(f"• Макс. в подходе: <b>{max_reps or '—'} раз</b>")
        lines.append(f"• Макс. за тренировку: <b>{max_total or '—'} раз</b>")
    elif exercise_type == "plank":
        max_dur = record.get("max_duration_min")
        lines.append(f"• Макс. время: <b>{max_dur or '—'} мин</b>")
    
    if progress["total_workouts"] == 0:
        lines.append("\n<i>Пока нет тренировок по этому упражнению.</i>")
    
    text = "\n".join(lines)
    
    await callback.message.edit_text(
        text,
        reply_markup=InlineKeyboardBuilder()
            .row(InlineKeyboardButton(text="➕ Записать тренировку", callback_data="workout_new"))
            .row(InlineKeyboardButton(text="📊 Другое упражнение", callback_data="workout_progress"))
            .row(InlineKeyboardButton(text="🔙 Назад", callback_data="workouts_menu"))
            .as_markup(),
        parse_mode="HTML",
    )
    await callback.answer()


# --- ИСТОРИЯ ТРЕНИРОВОК ---

@router.callback_query(F.data == "workout_history")
async def workout_history(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    sessions = await get_workout_sessions(user_id, limit=10)
    
    if not sessions:
        await callback.message.edit_text(
            "📭 История тренировок пуста.",
            reply_markup=InlineKeyboardBuilder()
                .add(InlineKeyboardButton(text="🔙 Назад", callback_data="workouts_menu"))
                .as_markup(),
        )
        await callback.answer()
        return
    
    lines = ["📊 <b>История тренировок</b>\n"]
    
    for session in sessions:
        date_short = session["date"][5:].replace("-", ".")
        duration = session["total_duration"]
        calories = session["total_calories"]
        count = session["exercises_count"]
        
        # Собираем краткое описание упражнений
        exercise_names = []
        for ex in session["exercises"][:3]:
            info = WORKOUTS.get(ex["workout_type"], {})
            emoji = info.get("emoji", "💪")
            name = info.get("name", ex["workout_type"])
            
            if ex.get("distance_km"):
                detail = f"{ex['distance_km']}км"
            elif ex.get("distance_m"):
                detail = f"{ex['distance_m']}м"
            elif ex.get("total_reps"):
                detail = f"{ex['sets']}×{ex['total_reps']}"
            else:
                detail = ""
            
            exercise_names.append(f"{emoji}{name} {detail}".strip())
        
        exercises_str = ", ".join(exercise_names)
        if count > 3:
            exercises_str += f" +{count-3}"
        
        lines.append(f"• {date_short}: {exercises_str}")
        lines.append(f"  ⏱️ {duration} мин / 🔥 {calories} ккал\n")
    
    await callback.message.edit_text(
        "\n".join(lines),
        reply_markup=InlineKeyboardBuilder()
            .row(InlineKeyboardButton(text="🏁 Новая тренировка", callback_data="workout_new"))
            .row(InlineKeyboardButton(text="🔙 Назад", callback_data="workouts_menu"))
            .as_markup(),
        parse_mode="HTML",
    )
    await callback.answer()
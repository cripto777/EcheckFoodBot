"""Обработчики: анализ блюд (фото и текст)."""

import logging
from aiogram import Router, F, types
from aiogram.fsm.context import FSMContext
import aiohttp

from config import BOT_TOKEN
from database import log_user_action, log_daily_meal, consume_ai_request
from ai_service import analyze_meal_with_ai, analyze_meal_from_text
from routers.common import (
    MealAnalysisState,
    get_main_menu_keyboard, get_meal_mode_keyboard, get_confirmation_keyboard,
    format_meal_result,
)

logger = logging.getLogger(__name__)
router = Router()


async def _download_photo(bot, file_id: str) -> bytes:
    file = await bot.get_file(file_id)
    async with aiohttp.ClientSession() as session:
        async with session.get(f"https://api.telegram.org/file/bot{BOT_TOKEN}/{file.file_path}") as resp:
            return await resp.read()


async def _save_meal_to_db(user_id: int, result: dict):
    dishes = result.get("dishes", [])
    total = result.get("total", {})
    meal_desc = ", ".join([d.get("name", "Блюдо") for d in dishes]) if dishes else "Блюдо"
    try:
        await log_daily_meal(
            user_id=user_id,
            meal_description=meal_desc,
            calories=total.get("calories", 0),
            proteins=total.get("proteins", 0),
            fats=total.get("fats", 0),
            carbs=total.get("carbs", 0),
            confidence=result.get("confidence", "medium"),
        )
    except Exception as e:
        logger.error(f"Ошибка сохранения в дневной рацион: {e}")


@router.callback_query(F.data == "analyze_meal")
async def start_meal_analysis(callback: types.CallbackQuery, state: FSMContext):
    await state.set_state(MealAnalysisState.waiting_for_mode)
    await callback.message.edit_text(
        "🍽️ <b>Оценка блюда</b>\n\n"
        "Выберите, как вы хотите описать блюдо:\n\n"
        "📷 <b>Фото</b> — пришлите снимок тарелки, я распознаю и переспрошу.\n"
        "✍️ <b>Текстом</b> — просто напишите, что ели (быстрее и дешевле).\n\n"
        "💡 В любом случае я попрошу подтвердить результат.",
        reply_markup=get_meal_mode_keyboard(),
        parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(MealAnalysisState.waiting_for_mode, F.data == "meal_mode_photo")
async def choose_photo_mode(callback: types.CallbackQuery, state: FSMContext):
    await state.set_state(MealAnalysisState.waiting_for_photo)
    await callback.message.edit_text(
        "📷 <b>Загрузка фото блюда</b>\n\n"
        "⚠️ <b>ВАЖНО! Прочитайте перед загрузкой:</b>\n\n"
        "1️⃣ Сначала <b>сфотографируйте</b> блюдо или еду на телефон.\n"
        "2️⃣ Затем <b>выберите изображение из галереи</b> телефона.\n"
        "3️⃣ И только потом <b>загрузите его в бота</b>.\n\n"
        "❌ <b>Прямая загрузка через камеру бота НЕ РАБОТАЕТ!</b> "
        "Бот не сможет обработать такое фото.\n\n"
        "💡 Сделайте фото → откройте галерею → прикрепите готовое фото сюда.",
        reply_markup=get_main_menu_keyboard(),
        parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(MealAnalysisState.waiting_for_mode, F.data == "meal_mode_text")
async def choose_text_mode(callback: types.CallbackQuery, state: FSMContext):
    await state.set_state(MealAnalysisState.waiting_for_text)
    await callback.message.edit_text(
        "✍️ Напишите, что вы ели и примерный вес.\n\n"
        "<b>Примеры:</b>\n"
        "• <code>Гречка 200г, куриная котлета 150г, салат из огурцов 100г</code>\n"
        "• <code>Овсянка на молоке 300г с бананом</code>\n"
        "• <code>Борщ, 2 кусочка хлеба, сметана</code>\n\n"
        "💡 Если не знаете вес — ничего страшного, я оценю стандартную порцию.",
        reply_markup=get_main_menu_keyboard(),
        parse_mode="HTML",
    )
    await callback.answer()


@router.message(MealAnalysisState.waiting_for_photo, F.photo)
async def process_meal_photo(message: types.Message, state: FSMContext):
    user_id = message.from_user.id

    allowed, _ = await consume_ai_request(user_id)
    if not allowed:
        await message.answer(
            "⚠️ Лимит ИИ-запросов на сегодня исчерпан (3 в день). Попробуйте снова завтра.",
            reply_markup=get_main_menu_keyboard(),
        )
        await state.clear()
        return

    status_msg = await message.answer("🍽️ Анализирую блюдо на фото...")

    photo = message.photo[-1]
    image_bytes = await _download_photo(message.bot, photo.file_id)

    await state.update_data(image_bytes=image_bytes, mode="photo")

    analysis_result = await analyze_meal_with_ai(image_bytes)

    if not analysis_result:
        await log_user_action(user_id, "meal_photo_fail", success=False)
        await status_msg.edit_text(
            "❌ Не удалось проанализировать блюдо. Попробуйте другое фото или режим '✍️ Текстом'.",
            reply_markup=get_main_menu_keyboard(),
        )
        await state.clear()
        return

    await log_user_action(user_id, "meal_photo_success")
    await state.update_data(meal_result=analysis_result)

    result_text = format_meal_result(analysis_result)
    await status_msg.edit_text(
        result_text,
        reply_markup=get_confirmation_keyboard(),
        parse_mode="HTML",
    )
    await state.set_state(MealAnalysisState.waiting_for_confirmation)


@router.message(MealAnalysisState.waiting_for_text)
async def process_text_description(message: types.Message, state: FSMContext):
    user_id = message.from_user.id
    if not message.text or len(message.text.strip()) < 3:
        await message.answer("Пожалуйста, опишите блюдо подробнее.")
        return

    allowed, _ = await consume_ai_request(user_id)
    if not allowed:
        await message.answer(
            "⚠️ Лимит ИИ-запросов на сегодня исчерпан (3 в день). Попробуйте снова завтра.",
            reply_markup=get_main_menu_keyboard(),
        )
        await state.clear()
        return

    status_msg = await message.answer("🍽️ Считаю калории и БЖУ...")

    await state.update_data(mode="text")

    analysis_result = await analyze_meal_from_text(message.text)

    if not analysis_result:
        await log_user_action(user_id, "meal_text_fail", success=False)
        await status_msg.edit_text(
            "❌ Не удалось проанализировать. Попробуйте описать подробнее.",
            reply_markup=get_main_menu_keyboard(),
        )
        await state.clear()
        return

    await log_user_action(user_id, "meal_text_success")
    await state.update_data(meal_result=analysis_result)

    result_text = format_meal_result(analysis_result)
    await status_msg.edit_text(
        result_text,
        reply_markup=get_confirmation_keyboard(),
        parse_mode="HTML",
    )
    await state.set_state(MealAnalysisState.waiting_for_confirmation)


@router.callback_query(MealAnalysisState.waiting_for_confirmation, F.data == "meal_confirm")
async def confirm_meal(callback: types.CallbackQuery, state: FSMContext):
    user_id = callback.from_user.id
    data = await state.get_data()
    meal_result = data.get("meal_result")

    if not meal_result:
        await callback.message.edit_text(
            "❌ Произошла ошибка. Начните заново.",
            reply_markup=get_main_menu_keyboard(),
        )
        await state.clear()
        await callback.answer()
        return

    await _save_meal_to_db(user_id, meal_result)
    await log_user_action(user_id, "meal_confirm")

    # --- НАЧИСЛЕНИЕ БАЛЛОВ ---
    from database import award_points, count_meals_today
    from routers.points import format_points_notification

    notification_parts = []

    # 1. Баллы за запись приёма пищи (10 баллов)
    award_result = await award_points(user_id, "meal_logged", 10, "Запись приёма пищи")
    if award_result["awarded"]:
        notification_parts.append(format_points_notification(award_result))

    # 2. Бонус "первая запись дня" (+5 баллов)
    first_meal_award = await award_points(user_id, "first_meal_of_day", 5, "Первая запись дня")
    if first_meal_award["awarded"]:
        notification_parts.append(format_points_notification(first_meal_award))

    # 3. Бонус "все 3 приёма за день" (+20 баллов)
    meals_count = await count_meals_today(user_id)
    if meals_count >= 3:
        perfect_award = await award_points(user_id, "perfect_day", 20, "Идеальный день (3 приёма)")
        if perfect_award["awarded"]:
            notification_parts.append(format_points_notification(perfect_award))

    points_text = "\n".join(notification_parts) if notification_parts else ""
    # --------------------------------

    dishes = meal_result.get("dishes", [])
    total = meal_result.get("total", {})
    meal_desc = ", ".join([d.get("name", "Блюдо") for d in dishes]) if dishes else "Блюдо"

    text = (
        f"✅ <b>Записано в дневной рацион!</b>\n\n"
        f"🍽️ {meal_desc}\n"
        f"🔥 {total.get('calories', 0)} ккал | "
        f"🥩 {total.get('proteins', 0)}г | "
        f"🧈 {total.get('fats', 0)}г | "
        f"🍞 {total.get('carbs', 0)}г\n"
        f"{points_text}\n"
        f"💡 Используйте '📊 Отчет за сегодня' для сводки."
    )

    await callback.message.edit_text(
        text,
        reply_markup=get_main_menu_keyboard(),
        parse_mode="HTML",
    )
    await state.clear()
    await callback.answer()


@router.callback_query(MealAnalysisState.waiting_for_confirmation, F.data == "meal_clarify")
async def clarify_meal(callback: types.CallbackQuery, state: FSMContext):
    await log_user_action(callback.from_user.id, "meal_clarify")
    await state.set_state(MealAnalysisState.waiting_for_clarification)
    await callback.message.edit_text(
        "✏️ Напишите, что на самом деле изображено на фото (или что вы ели), "
        "и примерный вес, если знаете.\n\n"
        "<b>Пример:</b>\n"
        "<code>Гречка 200г, свиная отбивная 150г, салат из помидоров со сметаной 100г</code>",
        reply_markup=get_main_menu_keyboard(),
        parse_mode="HTML",
    )
    await callback.answer()


@router.message(MealAnalysisState.waiting_for_clarification)
async def process_clarification(message: types.Message, state: FSMContext):
    user_id = message.from_user.id
    if not message.text or len(message.text.strip()) < 3:
        await message.answer("Пожалуйста, опишите подробнее.")
        return

    allowed, _ = await consume_ai_request(user_id)
    if not allowed:
        await message.answer(
            "⚠️ Лимит ИИ-запросов на сегодня исчерпан (3 в день). Попробуйте снова завтра.",
            reply_markup=get_main_menu_keyboard(),
        )
        await state.clear()
        return

    status_msg = await message.answer("🔄 Пересчитываю с учётом уточнений...")

    data = await state.get_data()
    mode = data.get("mode", "text")

    if mode == "photo" and data.get("image_bytes"):
        analysis_result = await analyze_meal_with_ai(
            data["image_bytes"],
            clarifications=message.text,
        )
    else:
        analysis_result = await analyze_meal_from_text(message.text)

    if not analysis_result:
        await status_msg.edit_text(
            "❌ Не удалось пересчитать. Попробуйте ещё раз.",
            reply_markup=get_main_menu_keyboard(),
        )
        await state.clear()
        return

    await state.update_data(meal_result=analysis_result)

    result_text = format_meal_result(analysis_result)
    await status_msg.edit_text(
        result_text,
        reply_markup=get_confirmation_keyboard(),
        parse_mode="HTML",
    )
    await state.set_state(MealAnalysisState.waiting_for_confirmation)


@router.message(MealAnalysisState.waiting_for_photo)
async def handle_wrong_meal_photo(message: types.Message):
    await message.answer(
        "Пожалуйста, отправьте <b>фотографию</b> блюда.",
        reply_markup=get_main_menu_keyboard(),
        parse_mode="HTML",
    )
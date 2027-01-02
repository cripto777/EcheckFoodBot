"""Обработчики: проверка этикеток."""

import logging
from aiogram import Router, F, types
from aiogram.fsm.context import FSMContext
import aiohttp

from config import BOT_TOKEN
from database import (
    log_check, increment_user_checks, log_learned_additive, log_user_action,
    consume_ai_request,
)
from ai_service import extract_text_with_ai, analyze_label_with_ai
from analyzers import (
    find_e_additives_in_text, find_bad_ingredients_in_text,
    parse_unknown_additives, save_learned_additives,
)
from routers.common import AnalysisState, get_main_menu_keyboard

logger = logging.getLogger(__name__)
router = Router()


async def _download_photo(bot, file_id: str) -> bytes:
    file = await bot.get_file(file_id)
    async with aiohttp.ClientSession() as session:
        async with session.get(f"https://api.telegram.org/file/bot{BOT_TOKEN}/{file.file_path}") as resp:
            return await resp.read()


@router.callback_query(F.data == "new_check")
async def start_check(callback: types.CallbackQuery, state: FSMContext):
    await state.set_state(AnalysisState.waiting_for_photo)
    await callback.message.edit_text(
        "📸 Отправьте фото этикетки с составом продукта.",
        reply_markup=get_main_menu_keyboard(),
    )
    await callback.answer()


@router.message(AnalysisState.waiting_for_photo, F.photo)
async def process_label_photo(message: types.Message, state: FSMContext):
    user_id = message.from_user.id

    allowed, _ = await consume_ai_request(user_id)
    if not allowed:
        await message.answer(
            "⚠️ Лимит ИИ-запросов на сегодня исчерпан (3 в день). Попробуйте снова завтра.",
            reply_markup=get_main_menu_keyboard(),
        )
        await state.clear()
        return

    status_msg = await message.answer("🔍 Этап 1/3: Извлекаю текст с фото...")

    photo = message.photo[-1]
    image_bytes = await _download_photo(message.bot, photo.file_id)

    ocr_text = await extract_text_with_ai(image_bytes)

    if not ocr_text or len(ocr_text) < 15:
        await status_msg.edit_text(
            "❌ Не удалось распознать текст. Попробуйте фото четче и ровнее.",
            reply_markup=get_main_menu_keyboard(),
        )
        try:
            await log_check(user_id, "ocr_fail", 0, 0)
            await increment_user_checks(user_id)
            await log_user_action(user_id, "label_check_fail", success=False)
        except Exception as e:
            logger.error(f"Ошибка логирования в БД: {e}")
        await state.clear()
        return

    await status_msg.edit_text("⚙️ Этап 2/3: Сверяю состав с базой данных...")

    found_main, found_learned, unknown_codes = find_e_additives_in_text(ocr_text)
    found_bad_ingredients = find_bad_ingredients_in_text(ocr_text)

    local_report = ""
    if found_main:
        local_report += "⚠️ ОБНАРУЖЕНЫ В ОСНОВНОЙ БАЗЕ (E-коды):\n"
        for item in found_main:
            local_report += f"• {item['code']} ({item['info']['name']}): {item['info']['danger']}. {item['info']['description']}\n"

    if found_learned:
        local_report += "\nℹ️ ИЗУЧЕНЫ РАНЕЕ (E-коды):\n"
        for item in found_learned:
            local_report += f"• {item['code']} ({item['info']['name']}): {item['info']['danger']}. {item['info']['description']}\n"

    if found_bad_ingredients:
        local_report += "\n⚠️ ОБНАРУЖЕНЫ ВРЕДНЫЕ ИНГРЕДИЕНТЫ (по названиям):\n"
        for item in found_bad_ingredients:
            local_report += f"• {item['info']['name']}: {item['info']['danger']}. {item['info']['description']}\n"

    if not found_main and not found_learned and not found_bad_ingredients:
        local_report = "✅ По базе опасных добавок и ингредиентов ничего не найдено."

    await status_msg.edit_text("🧠 Этап 3/3: Анализирую риски с помощью ИИ...")

    final_analysis = await analyze_label_with_ai(ocr_text, local_report, unknown_codes)

    learned_additives = parse_unknown_additives(final_analysis, unknown_codes)
    saved_count = save_learned_additives(learned_additives)

    for item in learned_additives:
        try:
            await log_learned_additive(item["code"], item["name"], user_id)
        except Exception as e:
            logger.error(f"Ошибка логирования добавки в БД: {e}")

    if saved_count > 0:
        final_analysis += f"\n\n💾 <i>Запомнил {saved_count} новых добавок для будущих проверок.</i>"

    total_additives_found = len(found_main) + len(found_learned) + len(found_bad_ingredients) + len(learned_additives)
    try:
        await log_check(user_id, "success", total_additives_found, saved_count)
        await increment_user_checks(user_id)
        await log_user_action(user_id, "label_check_success")
    except Exception as e:
        logger.error(f"Ошибка логирования в БД: {e}")

    response_text = f"📋 <b>Распознанный текст (фрагмент):</b>\n<i>{ocr_text[:200]}...</i>\n\n{final_analysis}"
    await status_msg.edit_text(response_text, reply_markup=get_main_menu_keyboard(), parse_mode="HTML")
    await state.clear()


@router.message(AnalysisState.waiting_for_photo)
async def handle_wrong_label_input(message: types.Message):
    await message.answer("Пожалуйста, отправьте <b>фотографию</b> этикетки.", reply_markup=get_main_menu_keyboard(), parse_mode="HTML")
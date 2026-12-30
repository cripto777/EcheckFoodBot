"""Обработчики: система баллов, уровней и достижений."""

import logging
from aiogram import Router, F, types
from aiogram.filters import Command
from aiogram.types import InlineKeyboardButton
from aiogram.utils.keyboard import InlineKeyboardBuilder

from database import (
    get_or_create_points, get_level_for_points, get_user_achievements,
    get_points_history, LEVELS, ACHIEVEMENTS,
)
from routers.common import get_main_menu_keyboard

logger = logging.getLogger(__name__)
router = Router()


def _format_points_screen(points_data: dict, achievements: list, level_info: dict) -> str:
    total = points_data["total_points"]
    streak = points_data["current_streak"]
    longest = points_data["longest_streak"]
    current_lvl = level_info["current"]
    next_lvl = level_info["next"]

    lines = [
        "🎮 <b>Ваши достижения</b>\n",
        f"{current_lvl['emoji']} <b>Уровень: {current_lvl['name']}</b> ({current_lvl['level']}/10)",
        f"🪙 <b>Баланс: {total} баллов</b>",
        f"🔥 Серия: <b>{streak} дней</b> подряд",
        f"🏆 Рекорд серии: <b>{longest} дней</b>\n",
    ]

    if next_lvl:
        lines.append(f"📊 До уровня «{next_lvl['name']}»: <b>{level_info['points_to_next']}</b> баллов\n")
    else:
        lines.append("🌟 <b>Вы достигли максимального уровня!</b>\n")

    earned_codes = {a["code"] for a in achievements}
    earned_list = []
    pending_list = []

    for code, info in ACHIEVEMENTS.items():
        if code in earned_codes:
            earned_list.append(f"✅ {info['emoji']} {info['name']}")
        else:
            pending_list.append(f"⬜ {info['emoji']} {info['name']}")

    lines.append(f"<b>🏆 Достижения ({len(earned_list)}/{len(ACHIEVEMENTS)}):</b>")
    if earned_list:
        lines.extend(earned_list)
    else:
        lines.append("<i>Пока нет полученных достижений</i>")

    if pending_list:
        lines.append(f"\n<b>🎯 В процессе ({len(pending_list)}):</b>")
        lines.extend(pending_list[:5])
        if len(pending_list) > 5:
            lines.append(f"<i>... и ещё {len(pending_list) - 5}</i>")

    return "\n".join(lines)


def _get_achievements_keyboard() -> InlineKeyboardBuilder:
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="📜 История баллов", callback_data="points_history"))
    builder.row(InlineKeyboardButton(text="🔙 Назад в меню", callback_data="back_to_menu"))
    return builder.as_markup()


@router.message(Command("balance"))
async def cmd_balance(message: types.Message):
    await _show_achievements_screen(message, message.from_user.id)


@router.callback_query(F.data == "achievements_menu")
async def achievements_menu_callback(callback: types.CallbackQuery):
    await _show_achievements_screen(callback.message, callback.from_user.id)
    await callback.answer()


async def _show_achievements_screen(message_or_edit, user_id: int):
    points_data = await get_or_create_points(user_id)
    achievements = await get_user_achievements(user_id)
    level_info = get_level_for_points(points_data["total_points"])

    text = _format_points_screen(points_data, achievements, level_info)

    if hasattr(message_or_edit, "edit_text"):
        await message_or_edit.edit_text(
            text, reply_markup=_get_achievements_keyboard(), parse_mode="HTML"
        )
    else:
        await message_or_edit.answer(
            text, reply_markup=_get_achievements_keyboard(), parse_mode="HTML"
        )


@router.callback_query(F.data == "points_history")
async def points_history_callback(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    history = await get_points_history(user_id, limit=15)

    if not history:
        await callback.message.edit_text(
            "📭 История баллов пуста.\n\n"
            "Начните пользоваться ботом, чтобы зарабатывать баллы!",
            reply_markup=InlineKeyboardBuilder()
                .add(InlineKeyboardButton(text="🔙 Назад", callback_data="achievements_menu"))
                .as_markup(),
        )
        await callback.answer()
        return

    lines = ["📜 <b>История баллов</b>\n"]
    for entry in history:
        date_short = entry["timestamp"][:16].replace("T", " ")
        desc = entry["description"] or entry["action_type"]
        if len(desc) > 40:
            desc = desc[:37] + "..."
        lines.append(f"• {date_short}: <b>+{entry['points']}</b> 🪙 — {desc}")

    await callback.message.edit_text(
        "\n".join(lines),
        reply_markup=InlineKeyboardBuilder()
            .add(InlineKeyboardButton(text="🔙 Назад", callback_data="achievements_menu"))
            .as_markup(),
        parse_mode="HTML",
    )
    await callback.answer()


def format_points_notification(award_result: dict) -> str:
    """Форматирует короткое сообщение о начислении баллов."""
    if not award_result.get("awarded"):
        return ""

    lines = [f"\n🎉 <b>+{award_result['points']} баллов!</b> Баланс: {award_result['total_points']} 🪙"]

    if award_result.get("level_up"):
        lvl = award_result["new_level"]
        lines.append(f"🆙 <b>Новый уровень: {lvl['emoji']} {lvl['name']}!</b>")

    for code in award_result.get("new_achievements", []):
        if code in ACHIEVEMENTS:
            info = ACHIEVEMENTS[code]
            lines.append(f"🏆 <b>Достижение: {info['emoji']} {info['name']}!</b>")

    return "\n".join(lines)
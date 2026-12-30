"""Обработчики: массовые рассылки и поиск пользователей."""

import asyncio
import logging
import time

from aiogram import Router, F, types
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import InlineKeyboardButton
from aiogram.utils.keyboard import InlineKeyboardBuilder

from config import ADMIN_ID
from database import (
    get_user_segments, get_users_by_segment,
    find_user_by_id, find_users_by_query,
    save_broadcast, get_broadcasts_history,
)

logger = logging.getLogger(__name__)
router = Router()

# Скорость рассылки: 1 сообщение в 10 секунд
BROADCAST_DELAY = 10

# Словарь активных рассылок для возможности отмены
active_broadcasts = {}

SEGMENT_NAMES = {
    "all": "👥 Всем пользователям",
    "active": "🟢 Активным (3 дня)",
    "medium": "🟡 Среднеактивным (7 дней)",
    "inactive": "🔴 Неактивным (30 дней)",
    "dead": "⚫️ Мёртвым (>30 дней)",
    "single": "🎯 Конкретному пользователю",
}


# --- FSM СОСТОЯНИЯ ---

class BroadcastState(StatesGroup):
    choosing_audience = State()
    waiting_for_user_id = State()
    waiting_for_message = State()
    waiting_for_confirmation = State()


class FindUserState(StatesGroup):
    waiting_for_query = State()


# --- ПРОВЕРКА АДМИНА ---

def _is_admin(user_id: int) -> bool:
    return user_id == ADMIN_ID


# --- ВСПОМОГАТЕЛЬНАЯ ФУНКЦИЯ ---

def _escape_html(text: str) -> str:
    """Экранирует специальные символы HTML."""
    if not text:
        return ""
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


# --- КЛАВИАТУРЫ ---

def _get_audience_keyboard(segments: dict) -> InlineKeyboardBuilder:
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(
        text=f"👥 Всем ({segments['all']})",
        callback_data="broadcast_aud_all"
    ))
    builder.row(InlineKeyboardButton(
        text=f"🟢 Активные (3 дня) — {segments['active']}",
        callback_data="broadcast_aud_active"
    ))
    builder.row(InlineKeyboardButton(
        text=f"🟡 Среднеактивные (7 дней) — {segments['medium']}",
        callback_data="broadcast_aud_medium"
    ))
    builder.row(InlineKeyboardButton(
        text=f"🔴 Неактивные (30 дней) — {segments['inactive']}",
        callback_data="broadcast_aud_inactive"
    ))
    builder.row(InlineKeyboardButton(
        text=f"⚫️ Мёртвые (>30 дней) — {segments['dead']}",
        callback_data="broadcast_aud_dead"
    ))
    builder.row(InlineKeyboardButton(
        text="🎯 Конкретному пользователю (по ID)",
        callback_data="broadcast_aud_single"
    ))
    builder.row(InlineKeyboardButton(text="❌ Отмена", callback_data="broadcast_cancel"))
    return builder.as_markup()


def _get_confirmation_keyboard() -> InlineKeyboardBuilder:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(text="✅ Отправить", callback_data="broadcast_confirm"),
        InlineKeyboardButton(text="❌ Отмена", callback_data="broadcast_cancel"),
    )
    return builder.as_markup()


# --- КОМАНДА /broadcast ---

@router.message(Command("broadcast"))
async def cmd_broadcast(message: types.Message, state: FSMContext):
    """Запуск новой рассылки."""
    if not _is_admin(message.from_user.id):
        return

    try:
        await state.clear()
        segments = await get_user_segments()
        total = segments["active"] + segments["medium"] + segments["inactive"] + segments["dead"]
        segments["all"] = total

        text = (
            "📨 <b>Новая рассылка</b>\n\n"
            "Выберите, кому отправить сообщение:\n\n"
            f"👥 Всем пользователям — <b>{segments['all']}</b>\n"
            f"🟢 Активным (3 дня) — <b>{segments['active']}</b>\n"
            f"🟡 Среднеактивным (7 дней) — <b>{segments['medium']}</b>\n"
            f"🔴 Неактивным (30 дней) — <b>{segments['inactive']}</b>\n"
            f"⚫️ Мёртвым (&gt;30 дней) — <b>{segments['dead']}</b>\n"
            "🎯 Конкретному пользователю (по ID)\n\n"
            f"⏱️ Скорость отправки: 1 сообщение в {BROADCAST_DELAY} секунд."
        )

        await state.set_state(BroadcastState.choosing_audience)
        await message.answer(text, reply_markup=_get_audience_keyboard(segments), parse_mode="HTML")

    except Exception as e:
        logger.error(f"❌ Ошибка в cmd_broadcast: {e}", exc_info=True)
        await message.answer(f"❌ Ошибка: {e}")


# --- ВЫБОР АУДИТОРИИ ---

@router.callback_query(BroadcastState.choosing_audience, F.data.startswith("broadcast_aud_"))
async def choose_audience(callback: types.CallbackQuery, state: FSMContext):
    try:
        if not _is_admin(callback.from_user.id):
            await callback.answer("⛔ У вас нет прав.", show_alert=True)
            return

        segment = callback.data.replace("broadcast_aud_", "")

        if segment == "single":
            await state.set_state(BroadcastState.waiting_for_user_id)
            await callback.message.edit_text(
                "🎯 <b>Отправка конкретному пользователю</b>\n\n"
                "Введите Telegram ID пользователя (число, например <code>391306219</code>).\n\n"
                "💡 ID можно узнать командой /find_user",
                parse_mode="HTML",
            )
            await callback.answer()
            return

        user_ids = await get_users_by_segment(segment)

        if not user_ids:
            await callback.message.edit_text(
                f"❌ В сегменте <b>{_escape_html(SEGMENT_NAMES.get(segment, segment))}</b> нет пользователей.",
                parse_mode="HTML",
            )
            await state.clear()
            await callback.answer()
            return

        await state.update_data(segment=segment, user_ids=user_ids)
        await state.set_state(BroadcastState.waiting_for_message)

        duration_min = len(user_ids) * BROADCAST_DELAY // 60
        duration_sec = len(user_ids) * BROADCAST_DELAY % 60

        await callback.message.edit_text(
            f"📨 Вы выбрали: <b>{_escape_html(SEGMENT_NAMES.get(segment, segment))}</b>\n"
            f"👥 Получателей: <b>{len(user_ids)}</b>\n"
            f"⏱️ Примерное время рассылки: <b>{duration_min} мин {duration_sec} сек</b>\n\n"
            "Отправьте сообщение, которое хотите разослать.\n\n"
            "Поддерживается:\n"
            "• Текст (с HTML-разметкой: &lt;b&gt;жирный&lt;/b&gt;, &lt;i&gt;курсив&lt;/i&gt;)\n"
            "• Фото с подписью\n"
            "• Только фото (без текста)",
            parse_mode="HTML",
        )
        await callback.answer()

    except Exception as e:
        logger.error(f"❌ Ошибка в choose_audience: {e}", exc_info=True)
        await callback.answer("❌ Произошла ошибка. Попробуйте ещё раз.", show_alert=True)


# --- ВВОД ID КОНКРЕТНОГО ПОЛЬЗОВАТЕЛЯ ---

@router.message(BroadcastState.waiting_for_user_id)
async def process_user_id(message: types.Message, state: FSMContext):
    if not _is_admin(message.from_user.id):
        return

    try:
        user_id = int(message.text.strip())
    except ValueError:
        await message.answer("❌ ID должен быть числом. Попробуйте ещё раз.")
        return

    user = await find_user_by_id(user_id)
    if not user:
        await message.answer(
            f"❌ Пользователь с ID <code>{user_id}</code> не найден в базе.\n\n"
            "💡 Убедитесь, что пользователь хотя бы раз запускал бота (/start).",
            parse_mode="HTML",
        )
        return

    display = _escape_html(user["first_name"] or user["username"] or "Без имени")
    username_str = f"@{user['username']}" if user["username"] else "нет"

    await state.update_data(segment="single", user_ids=[user_id])
    await state.set_state(BroadcastState.waiting_for_message)

    await message.answer(
        f"✅ Пользователь найден:\n\n"
        f"👤 Имя: <b>{display}</b>\n"
        f"🆔 Username: {username_str}\n"
        f"🆔 ID: <code>{user['user_id']}</code>\n"
        f"📸 Проверок: {user['total_checks']}\n\n"
        "Теперь отправьте сообщение для этого пользователя.",
        parse_mode="HTML",
    )


# --- ПОЛУЧЕНИЕ СООБЩЕНИЯ ДЛЯ РАССЫЛКИ ---

@router.message(BroadcastState.waiting_for_message, F.text)
async def receive_broadcast_text(message: types.Message, state: FSMContext):
    if not _is_admin(message.from_user.id):
        return

    await state.update_data(
        message_text=message.text,
        message_type="text",
        file_id=None,
    )
    await _show_preview(message, state)


@router.message(BroadcastState.waiting_for_message, F.photo)
async def receive_broadcast_photo(message: types.Message, state: FSMContext):
    if not _is_admin(message.from_user.id):
        return

    photo = message.photo[-1]
    await state.update_data(
        message_text=message.caption or "",
        message_type="photo",
        file_id=photo.file_id,
    )
    await _show_preview(message, state)


@router.message(BroadcastState.waiting_for_message)
async def receive_broadcast_unsupported(message: types.Message):
    if not _is_admin(message.from_user.id):
        return
    await message.answer(
        "❌ Поддерживаются только текст и фото. Отправьте текст или фото с подписью."
    )


async def _show_preview(message: types.Message, state: FSMContext):
    """Показывает предпросмотр сообщения."""
    data = await state.get_data()
    segment = data.get("segment", "unknown")
    user_ids = data.get("user_ids", [])
    message_text = data.get("message_text", "")
    message_type = data.get("message_type", "text")
    file_id = data.get("file_id")

    segment_name = SEGMENT_NAMES.get(segment, segment)
    if segment == "single":
        segment_name = f"🎯 Конкретному пользователю (ID: {user_ids[0]})"

    duration_min = len(user_ids) * BROADCAST_DELAY // 60
    duration_sec = len(user_ids) * BROADCAST_DELAY % 60

    preview_text = (
        f"📨 <b>Предпросмотр рассылки</b>\n\n"
        f"🎯 Аудитория: <b>{_escape_html(segment_name)}</b>\n"
        f"👥 Получателей: <b>{len(user_ids)}</b>\n"
        f"⏱️ Время отправки: ~<b>{duration_min} мин {duration_sec} сек</b>\n\n"
        f"📝 <b>Содержимое сообщения:</b>\n"
    )

    if message_type == "photo":
        preview_text += "<i>(фото + подпись)</i>\n\n"
        if message_text:
            preview_text += f"<i>{_escape_html(message_text[:300])}</i>"
        else:
            preview_text += "<i>(без подписи)</i>"
    else:
        # В предпросмотре экранируем, чтобы показать как есть
        preview_text += f"\n{_escape_html(message_text[:500])}"

    if len(message_text) > 500:
        preview_text += "\n\n<i>(обрезано для предпросмотра)</i>"

    if message_type == "photo" and file_id:
        await message.answer_photo(
            photo=file_id,
            caption=preview_text,
            reply_markup=_get_confirmation_keyboard(),
            parse_mode="HTML",
        )
    else:
        await message.answer(
            preview_text,
            reply_markup=_get_confirmation_keyboard(),
            parse_mode="HTML",
        )

    await state.set_state(BroadcastState.waiting_for_confirmation)


# --- ПОДТВЕРЖДЕНИЕ И ОТМЕНА ---

@router.callback_query(BroadcastState.waiting_for_confirmation, F.data == "broadcast_confirm")
async def confirm_broadcast(callback: types.CallbackQuery, state: FSMContext):
    if not _is_admin(callback.from_user.id):
        await callback.answer("⛔ У вас нет прав.", show_alert=True)
        return

    data = await state.get_data()
    user_ids = data.get("user_ids", [])
    segment = data.get("segment", "unknown")
    message_text = data.get("message_text", "")
    message_type = data.get("message_type", "text")
    file_id = data.get("file_id")

    await state.clear()

    active_broadcasts[callback.from_user.id] = {"cancelled": False}

    await callback.message.edit_text(
        f"🚀 <b>Рассылка запущена!</b>\n\n"
        f"👥 Получателей: <b>{len(user_ids)}</b>\n"
        f"⏱️ Скорость: 1 сообщение в {BROADCAST_DELAY} секунд\n\n"
        "Я буду присылать отчёты каждые 10 сообщений.\n"
        "Для отмены используйте /broadcast_cancel",
        parse_mode="HTML",
    )
    await callback.answer()

    # Запускаем рассылку
    start_time = time.time()
    delivered = 0
    failed = 0

    for i, user_id in enumerate(user_ids):
        # Проверяем флаг отмены
        if active_broadcasts.get(callback.from_user.id, {}).get("cancelled"):
            try:
                await callback.bot.send_message(
                    callback.from_user.id,
                    f"⛔ <b>Рассылка отменена вами.</b>\n\n"
                    f"📨 Успели отправить: {delivered}\n"
                    f"❌ Ошибок: {failed}\n"
                    f"⏸️ Осталось: {len(user_ids) - i}",
                    parse_mode="HTML",
                )
            except Exception:
                pass
            break

        try:
            if message_type == "photo" and file_id:
                await callback.bot.send_photo(
                    user_id,
                    photo=file_id,
                    caption=message_text if message_text else None,
                    parse_mode="HTML" if message_text else None,
                )
            else:
                await callback.bot.send_message(
                    user_id,
                    message_text,
                    parse_mode="HTML",
                )
            delivered += 1
        except Exception as e:
            failed += 1
            logger.warning(f"Не удалось отправить сообщение пользователю {user_id}: {e}")

        # Промежуточный отчёт каждые 10 сообщений
        if (i + 1) % 10 == 0 and (i + 1) < len(user_ids):
            try:
                await callback.bot.send_message(
                    callback.from_user.id,
                    f"📊 <b>Промежуточный отчёт</b>\n\n"
                    f"📨 Отправлено: {delivered}\n"
                    f"❌ Ошибок: {failed}\n"
                    f"⏳ Осталось: {len(user_ids) - i - 1}",
                    parse_mode="HTML",
                )
            except Exception:
                pass

        await asyncio.sleep(BROADCAST_DELAY)

    active_broadcasts.pop(callback.from_user.id, None)

    duration = int(time.time() - start_time)

    # Сохраняем в историю
    try:
        await save_broadcast(
            admin_id=callback.from_user.id,
            segment=segment,
            recipients_count=len(user_ids),
            delivered_count=delivered,
            failed_count=failed,
            message_text=message_text[:1000],
            has_photo=(message_type == "photo"),
            duration_seconds=duration,
        )
    except Exception as e:
        logger.error(f"Ошибка сохранения рассылки в историю: {e}")

    duration_min = duration // 60
    duration_sec = duration % 60

    final_text = (
        f"✅ <b>Рассылка завершена!</b>\n\n"
        f"📨 Доставлено: <b>{delivered}</b>\n"
        f"❌ Ошибок: <b>{failed}</b>\n"
        f"⏱️ Время: <b>{duration_min} мин {duration_sec} сек</b>\n"
    )

    if failed > 0:
        final_text += "\n💡 Ошибки обычно означают, что пользователь заблокировал бота."

    try:
        await callback.bot.send_message(
            callback.from_user.id,
            final_text,
            parse_mode="HTML",
        )
    except Exception as e:
        logger.error(f"Ошибка отправки финального отчёта: {e}")


@router.callback_query(F.data == "broadcast_cancel")
async def cancel_broadcast(callback: types.CallbackQuery, state: FSMContext):
    if not _is_admin(callback.from_user.id):
        await callback.answer()
        return

    if callback.from_user.id in active_broadcasts:
        active_broadcasts[callback.from_user.id]["cancelled"] = True
        await callback.answer("⛔ Отменяю рассылку...")
        return

    await state.clear()
    try:
        await callback.message.edit_text("❌ Рассылка отменена.")
    except Exception:
        pass
    await callback.answer()


@router.message(Command("broadcast_cancel"))
async def cmd_broadcast_cancel(message: types.Message):
    if not _is_admin(message.from_user.id):
        return

    if message.from_user.id in active_broadcasts:
        active_broadcasts[message.from_user.id]["cancelled"] = True
        await message.answer("⛔ Сигнал отмены отправлен. Рассылка остановится после текущего сообщения.")
    else:
        await message.answer("ℹ️ Активных рассылок нет.")


# --- ИСТОРИЯ РАССЫЛОК ---

@router.message(Command("broadcasts_history"))
async def cmd_broadcasts_history(message: types.Message):
    if not _is_admin(message.from_user.id):
        return

    history = await get_broadcasts_history(10)

    if not history:
        await message.answer("📭 История рассылок пуста.")
        return

    lines = ["📜 <b>История последних рассылок</b>\n"]

    for bc in history:
        date_short = bc["sent_at"][:16].replace("T", " ")
        segment_name = _escape_html(SEGMENT_NAMES.get(bc["segment"], bc["segment"]))
        photo_mark = "📷 " if bc["has_photo"] else ""

        duration_min = bc["duration_seconds"] // 60
        duration_sec = bc["duration_seconds"] % 60

        preview = _escape_html(bc["message_text"][:60].replace("\n", " "))
        if len(bc["message_text"]) > 60:
            preview += "..."

        lines.append(
            f"<b>#{bc['id']}</b> — {date_short}\n"
            f"🎯 {segment_name}\n"
            f"📨 {photo_mark}{preview}\n"
            f"✅ {bc['delivered_count']} / ❌ {bc['failed_count']} / ⏱️ {duration_min}:{duration_sec:02d}\n"
        )

    await message.answer("\n".join(lines), parse_mode="HTML")


# --- ПОИСК ПОЛЬЗОВАТЕЛЯ ---

@router.message(Command("find_user"))
async def cmd_find_user(message: types.Message, state: FSMContext):
    if not _is_admin(message.from_user.id):
        return

    args = message.text.split(maxsplit=1)
    if len(args) > 1:
        query = args[1].strip()
        await _show_search_results(message, query)
        return

    await state.set_state(FindUserState.waiting_for_query)
    await message.answer(
        "🔍 <b>Поиск пользователя</b>\n\n"
        "Введите:\n"
        "• Telegram ID (число, например <code>391306219</code>)\n"
        "• Username (например <code>@sergoshkas</code> или <code>sergoshkas</code>)\n"
        "• Имя (например <code>Sergey</code>)",
        parse_mode="HTML",
    )


@router.message(FindUserState.waiting_for_query)
async def process_find_query(message: types.Message, state: FSMContext):
    if not _is_admin(message.from_user.id):
        return

    query = message.text.strip()
    await _show_search_results(message, query)
    await state.clear()


async def _show_search_results(message: types.Message, query: str):
    # Сначала пробуем как ID
    try:
        user_id = int(query)
        user = await find_user_by_id(user_id)
        if user:
            await _format_user_card(message, user)
            return
        else:
            await message.answer(
                f"❌ Пользователь с ID <code>{user_id}</code> не найден.",
                parse_mode="HTML",
            )
            return
    except ValueError:
        pass

    users = await find_users_by_query(query, limit=5)

    if not users:
        await message.answer(
            f"❌ По запросу <b>{_escape_html(query)}</b> ничего не найдено.",
            parse_mode="HTML",
        )
        return

    await message.answer(
        f"🔍 <b>Найдено пользователей: {len(users)}</b>",
        parse_mode="HTML",
    )
    for user in users:
        await _format_user_card_inline(message, user)


async def _format_user_card(message: types.Message, user: dict):
    display = _escape_html(user["first_name"] or user["username"] or "Без имени")
    username_str = f"@{user['username']}" if user.get("username") else "нет"

    text = (
        f"👤 <b>Пользователь найден</b>\n\n"
        f"🆔 ID: <code>{user['user_id']}</code>\n"
        f"👤 Имя: <b>{display}</b>\n"
        f"🆔 Username: {username_str}\n"
        f"📅 Первый запуск: {user['first_seen_at'][:10]}\n"
        f"🕐 Последняя активность: {user['last_seen_at'][:10]}\n"
        f"📸 Проверок: <b>{user['total_checks']}</b>"
    )
    await message.answer(text, parse_mode="HTML")


async def _format_user_card_inline(message: types.Message, user: dict):
    display = _escape_html(user["first_name"] or user["username"] or "Без имени")
    username_str = f"@{user['username']}" if user.get("username") else "—"

    text = (
        f"👤 <b>{display}</b>\n"
        f"🆔 ID: <code>{user['user_id']}</code> | Username: {username_str}\n"
        f"📸 Проверок: {user['total_checks']} | "
        f"Активность: {user['last_seen_at'][:10]}\n"
    )
    await message.answer(text, parse_mode="HTML")
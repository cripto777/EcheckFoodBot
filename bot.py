"""Точка входа: инициализация бота и подключение роутеров."""

import sys
import subprocess
import asyncio
import logging

# --- ЖЕЛЕЗОБЕТОННАЯ УСТАНОВКА ЗАВИСИМОСТЕЙ ---
def ensure_packages_installed():
    required = ["aiosqlite", "apscheduler"]
    for pkg in required:
        try:
            __import__(pkg.replace("-", "_"))
        except ImportError:
            print(f"⏳ Установка {pkg}...")
            subprocess.check_call([sys.executable, "-m", "pip", "install", pkg])
            print(f"✅ {pkg} установлен!")

ensure_packages_installed()
# ------------------------------------------------

from aiogram import Bot, Dispatcher
from dotenv import load_dotenv

from config import BOT_TOKEN, OPENROUTER_API_KEY
from database import init_db
from scheduler import setup_scheduler

# Импортируем все роутеры
from routers import (
    start, label, meal, reminders, daily, admin,
    profile, broadcast, weight, points, workouts,
)

load_dotenv()

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# --- ИНИЦИАЛИЗАЦИЯ ---

if not OPENROUTER_API_KEY or not OPENROUTER_API_KEY.startswith("sk-or-"):
    logger.error("⚠️ OPENROUTER_API_KEY не найден или неверный формат!")
else:
    logger.info("✅ API ключ OpenRouter загружен корректно.")

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()

# --- ПОДКЛЮЧЕНИЕ РОУТЕРОВ ---
dp.include_router(start.router)
dp.include_router(profile.router)
dp.include_router(weight.router)
dp.include_router(points.router)
dp.include_router(workouts.router)
dp.include_router(label.router)
dp.include_router(meal.router)
dp.include_router(reminders.router)
dp.include_router(daily.router)
dp.include_router(broadcast.router)
dp.include_router(admin.router)

print("✅ Подключены роутеры: start, profile, weight, points, workouts, label, meal, reminders, daily, broadcast, admin")


# --- ТОЧКА ВХОДА ---

async def main():
    from analyzers import MAIN_DB, LEARNED_DB, BAD_INGREDIENTS_DB

    await init_db()
    print("🤖 Бот EcheckFoodBot запущен...")
    print(f"📚 Загружено: {len(MAIN_DB)} E-кодов + {len(BAD_INGREDIENTS_DB)} ингредиентов + {len(LEARNED_DB)} изученных.")

    setup_scheduler(bot)

    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
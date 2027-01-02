"""Конфигурация проекта: загрузка .env, константы, загрузка JSON-баз."""

import os
import json
import shutil
import tempfile
import logging
from dotenv import load_dotenv

load_dotenv()

# Часовой пояс для дат, напоминаний и SQLite-запросов (Минск, UTC+3)
import time as _time
os.environ.setdefault("TZ", "Europe/Minsk")
if hasattr(_time, "tzset"):
    _time.tzset()

# --- ПУТИ ---
DATA_DIR = os.getenv("DATA_DIR", ".")
DB_PATH = os.path.join(DATA_DIR, "bot.db")
LEARNED_DB_PATH = os.path.join(DATA_DIR, "learned_additives.json")

# --- TELEGRAM & API ---
BOT_TOKEN = os.getenv("BOT_TOKEN")
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY")
ADMIN_ID = int(os.getenv("ADMIN_ID", 0))
AI_DAILY_LIMIT = 3  # Сколько ИИ-запросов может сделать один пользователь в день
MODEL_NAME = "qwen/qwen2.5-vl-72b-instruct"
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
OPENROUTER_REFERER = "https://github.com/cripto777/EcheckFoodBot"
OPENROUTER_TITLE = "EcheckFoodBot"

# --- ЛОГИРОВАНИЕ ---
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# --- ЗАГРУЗКА JSON-БАЗ ---

def load_main_db() -> dict:
    try:
        with open("e_additives.json", "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        logger.error("Файл e_additives.json не найден!")
        return {}

def load_learned_db() -> dict:
    try:
        with open(LEARNED_DB_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}

def load_bad_ingredients_db() -> dict:
    try:
        with open("bad_ingredients.json", "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        logger.warning("Файл bad_ingredients.json не найден, поиск по названиям отключён.")
        return {}

def atomic_json_save(filepath: str, data: dict):
    """Атомарная запись JSON (безопасно при сбоях)."""
    dir_name = os.path.dirname(filepath) or "."
    os.makedirs(dir_name, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=dir_name, delete=False, encoding="utf-8") as tmp:
        json.dump(data, tmp, ensure_ascii=False, indent=2)
        tmp_path = tmp.name
    shutil.move(tmp_path, filepath)
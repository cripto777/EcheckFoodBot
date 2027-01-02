"""Работа с SQLite: инициализация БД, пользователи, проверки, дневной рацион, действия, напоминания, профили, рассылки, вес, баллы, тренировки."""

import os
import json
import aiosqlite
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from config import DB_PATH, DATA_DIR

logger = logging.getLogger(__name__)

LOCAL_TZ = ZoneInfo("Europe/Minsk")


def local_now() -> datetime:
    """Текущее время по Минску (наивное, чтобы формат совпадал с прежними записями)."""
    return datetime.now(LOCAL_TZ).replace(tzinfo=None)


def local_today() -> str:
    return local_now().strftime("%Y-%m-%d")


_shared_db: aiosqlite.Connection | None = None


async def _connect_db() -> aiosqlite.Connection:
    """Одно общее соединение с SQLite и режим WAL."""
    global _shared_db
    if _shared_db is None:
        db = await aiosqlite.connect(DB_PATH)
        await db.execute("PRAGMA journal_mode=WAL")
        await db.execute("PRAGMA busy_timeout=5000")
        _shared_db = db
    return _shared_db


@asynccontextmanager
async def _db():
    db = await _connect_db()
    yield db


async def init_db():
    """Создаёт все таблицы при старте бота."""
    os.makedirs(DATA_DIR, exist_ok=True)

    async with _db() as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                username TEXT,
                first_name TEXT,
                first_seen_at TEXT NOT NULL,
                last_seen_at TEXT NOT NULL,
                total_checks INTEGER DEFAULT 0,
                subscription_status TEXT DEFAULT 'free',
                subscription_expires TEXT,
                reminders_enabled INTEGER DEFAULT 0
            )
        """)

        try:
            await db.execute("ALTER TABLE users ADD COLUMN reminders_enabled INTEGER DEFAULT 0")
        except aiosqlite.OperationalError:
            pass

        await db.execute("""
            CREATE TABLE IF NOT EXISTS checks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                timestamp TEXT NOT NULL,
                status TEXT NOT NULL,
                additives_found INTEGER DEFAULT 0,
                new_additives_learned INTEGER DEFAULT 0,
                FOREIGN KEY (user_id) REFERENCES users(user_id)
            )
        """)

        await db.execute("""
            CREATE TABLE IF NOT EXISTS learned_additives_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                code TEXT NOT NULL,
                name TEXT NOT NULL,
                learned_at TEXT NOT NULL,
                learned_from_user_id INTEGER
            )
        """)

        await db.execute("""
            CREATE TABLE IF NOT EXISTS daily_meals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                date TEXT NOT NULL,
                meal_description TEXT NOT NULL,
                calories REAL DEFAULT 0,
                proteins REAL DEFAULT 0,
                fats REAL DEFAULT 0,
                carbs REAL DEFAULT 0,
                confidence TEXT DEFAULT 'medium',
                timestamp TEXT NOT NULL
            )
        """)

        await db.execute("""
            CREATE TABLE IF NOT EXISTS meal_reminders (
                user_id INTEGER PRIMARY KEY,
                breakfast_time TEXT DEFAULT '09:00',
                lunch_time TEXT DEFAULT '13:00',
                dinner_time TEXT DEFAULT '19:00',
                breakfast_enabled INTEGER DEFAULT 1,
                lunch_enabled INTEGER DEFAULT 1,
                dinner_enabled INTEGER DEFAULT 1,
                FOREIGN KEY (user_id) REFERENCES users(user_id)
            )
        """)

        await db.execute("""
            CREATE TABLE IF NOT EXISTS user_actions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                action_type TEXT NOT NULL,
                timestamp TEXT NOT NULL,
                success INTEGER DEFAULT 1,
                metadata TEXT
            )
        """)

        await db.execute("""
            CREATE TABLE IF NOT EXISTS user_profiles (
                user_id INTEGER PRIMARY KEY,
                weight REAL,
                height REAL,
                age INTEGER,
                gender TEXT,
                activity_level TEXT DEFAULT 'moderate',
                goal_type TEXT DEFAULT 'maintenance',
                custom_calories INTEGER,
                custom_proteins REAL,
                custom_fats REAL,
                custom_carbs REAL,
                profile_completed INTEGER DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                target_weight REAL,
                weigh_in_day INTEGER,
                FOREIGN KEY (user_id) REFERENCES users(user_id)
            )
        """)

        try:
            await db.execute("ALTER TABLE user_profiles ADD COLUMN target_weight REAL")
        except aiosqlite.OperationalError:
            pass
        try:
            await db.execute("ALTER TABLE user_profiles ADD COLUMN weigh_in_day INTEGER")
        except aiosqlite.OperationalError:
            pass

        await db.execute("""
            CREATE TABLE IF NOT EXISTS broadcasts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                admin_id INTEGER NOT NULL,
                segment TEXT NOT NULL,
                recipients_count INTEGER NOT NULL,
                delivered_count INTEGER DEFAULT 0,
                failed_count INTEGER DEFAULT 0,
                message_text TEXT,
                has_photo INTEGER DEFAULT 0,
                sent_at TEXT NOT NULL,
                duration_seconds INTEGER DEFAULT 0
            )
        """)

        await db.execute("""
            CREATE TABLE IF NOT EXISTS weight_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                date TEXT NOT NULL,
                weight REAL NOT NULL,
                timestamp TEXT NOT NULL
            )
        """)

        await db.execute("""
            CREATE TABLE IF NOT EXISTS user_points (
                user_id INTEGER PRIMARY KEY,
                total_points INTEGER DEFAULT 0,
                current_streak INTEGER DEFAULT 0,
                longest_streak INTEGER DEFAULT 0,
                last_action_date TEXT,
                level INTEGER DEFAULT 1,
                FOREIGN KEY (user_id) REFERENCES users(user_id)
            )
        """)

        await db.execute("""
            CREATE TABLE IF NOT EXISTS points_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                action_type TEXT NOT NULL,
                points INTEGER NOT NULL,
                description TEXT,
                timestamp TEXT NOT NULL
            )
        """)

        await db.execute("""
            CREATE TABLE IF NOT EXISTS user_achievements (
                user_id INTEGER NOT NULL,
                achievement_code TEXT NOT NULL,
                earned_at TEXT NOT NULL,
                PRIMARY KEY (user_id, achievement_code)
            )
        """)

        # Таблица тренировок (с сессиями)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS workouts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                session_id TEXT NOT NULL,
                workout_type TEXT NOT NULL,
                duration_minutes INTEGER NOT NULL,
                calories_burned REAL NOT NULL,
                date TEXT NOT NULL,
                timestamp TEXT NOT NULL,
                distance_km REAL,
                distance_m INTEGER,
                sets INTEGER,
                reps_json TEXT,
                total_reps INTEGER
            )
        """)

        # Миграция: добавляем новые колонки в workouts, если их нет
        for col_sql in [
            "ALTER TABLE workouts ADD COLUMN distance_km REAL",
            "ALTER TABLE workouts ADD COLUMN distance_m INTEGER",
            "ALTER TABLE workouts ADD COLUMN sets INTEGER",
            "ALTER TABLE workouts ADD COLUMN reps_json TEXT",
            "ALTER TABLE workouts ADD COLUMN total_reps INTEGER",
            "ALTER TABLE workouts ADD COLUMN session_id TEXT DEFAULT ''",
        ]:
            try:
                await db.execute(col_sql)
            except aiosqlite.OperationalError:
                pass

        await db.execute("""
            CREATE TABLE IF NOT EXISTS ai_daily_usage (
                user_id INTEGER NOT NULL,
                date TEXT NOT NULL,
                requests INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (user_id, date)
            )
        """)

        # Индексы
        await db.execute("CREATE INDEX IF NOT EXISTS idx_checks_user ON checks(user_id)")
        await db.execute("CREATE INDEX IF NOT EXISTS idx_checks_timestamp ON checks(timestamp)")
        await db.execute("CREATE INDEX IF NOT EXISTS idx_daily_meals_user_date ON daily_meals(user_id, date)")
        await db.execute("CREATE INDEX IF NOT EXISTS idx_user_actions_user ON user_actions(user_id)")
        await db.execute("CREATE INDEX IF NOT EXISTS idx_user_actions_timestamp ON user_actions(timestamp)")
        await db.execute("CREATE INDEX IF NOT EXISTS idx_user_actions_type ON user_actions(action_type)")
        await db.execute("CREATE INDEX IF NOT EXISTS idx_broadcasts_sent_at ON broadcasts(sent_at)")
        await db.execute("CREATE INDEX IF NOT EXISTS idx_weight_log_user_date ON weight_log(user_id, date)")
        await db.execute("CREATE INDEX IF NOT EXISTS idx_points_history_user ON points_history(user_id)")
        await db.execute("CREATE INDEX IF NOT EXISTS idx_points_history_date ON points_history(timestamp)")
        await db.execute("CREATE INDEX IF NOT EXISTS idx_workouts_user_date ON workouts(user_id, date)")
        await db.execute("CREATE INDEX IF NOT EXISTS idx_workouts_type ON workouts(user_id, workout_type)")
        await db.execute("CREATE INDEX IF NOT EXISTS idx_workouts_session ON workouts(session_id)")

        await db.commit()

    logger.info(f"✅ База данных инициализирована: {DB_PATH}")


# --- ПОЛЬЗОВАТЕЛИ ---

async def upsert_user(user_id: int, username: str, first_name: str):
    now = local_now().isoformat()
    async with _db() as db:
        async with db.execute("SELECT user_id FROM users WHERE user_id = ?", (user_id,)) as cursor:
            exists = await cursor.fetchone()

        if exists:
            await db.execute(
                "UPDATE users SET last_seen_at = ?, username = ?, first_name = ? WHERE user_id = ?",
                (now, username, first_name, user_id)
            )
        else:
            await db.execute(
                "INSERT INTO users (user_id, username, first_name, first_seen_at, last_seen_at) VALUES (?, ?, ?, ?, ?)",
                (user_id, username, first_name, now, now)
            )
        await db.commit()


async def increment_user_checks(user_id: int):
    async with _db() as db:
        await db.execute("UPDATE users SET total_checks = total_checks + 1 WHERE user_id = ?", (user_id,))
        await db.commit()


async def set_reminders_enabled(user_id: int, enabled: bool):
    async with _db() as db:
        await db.execute(
            "UPDATE users SET reminders_enabled = ? WHERE user_id = ?",
            (1 if enabled else 0, user_id)
        )
        await db.commit()


async def get_users_with_reminders() -> list:
    async with _db() as db:
        async with db.execute(
            "SELECT user_id FROM users WHERE reminders_enabled = 1"
        ) as cursor:
            rows = await cursor.fetchall()
            return [row[0] for row in rows]


# --- ПРОВЕРКИ ЭТИКЕТОК ---

async def log_check(user_id: int, status: str, additives_found: int, new_additives_learned: int):
    now = local_now().isoformat()
    async with _db() as db:
        await db.execute(
            "INSERT INTO checks (user_id, timestamp, status, additives_found, new_additives_learned) VALUES (?, ?, ?, ?, ?)",
            (user_id, now, status, additives_found, new_additives_learned)
        )
        await db.commit()


async def log_learned_additive(code: str, name: str, user_id: int):
    now = local_now().isoformat()
    async with _db() as db:
        await db.execute(
            "INSERT INTO learned_additives_log (code, name, learned_at, learned_from_user_id) VALUES (?, ?, ?, ?)",
            (code, name, now, user_id)
        )
        await db.commit()


# --- ДНЕВНОЙ РАЦИОН ---

async def log_daily_meal(user_id: int, meal_description: str, calories: float,
                         proteins: float, fats: float, carbs: float, confidence: str = "medium"):
    now = local_now()
    date_str = now.strftime("%Y-%m-%d")
    async with _db() as db:
        await db.execute(
            """INSERT INTO daily_meals
               (user_id, date, meal_description, calories, proteins, fats, carbs, confidence, timestamp)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (user_id, date_str, meal_description, calories, proteins, fats, carbs, confidence, now.isoformat())
        )
        await db.commit()


async def get_today_meals(user_id: int) -> list:
    date_str = local_now().strftime("%Y-%m-%d")
    async with _db() as db:
        async with db.execute(
            """SELECT meal_description, calories, proteins, fats, carbs, confidence, timestamp
               FROM daily_meals WHERE user_id = ? AND date = ? ORDER BY timestamp DESC""",
            (user_id, date_str)
        ) as cursor:
            return await cursor.fetchall()


async def get_today_totals(user_id: int) -> dict:
    date_str = local_now().strftime("%Y-%m-%d")
    async with _db() as db:
        async with db.execute(
            """SELECT SUM(calories), SUM(proteins), SUM(fats), SUM(carbs), COUNT(*)
               FROM daily_meals WHERE user_id = ? AND date = ?""",
            (user_id, date_str)
        ) as cursor:
            row = await cursor.fetchone()
            if row and row[0] is not None:
                return {
                    "calories": round(row[0] or 0, 1),
                    "proteins": round(row[1] or 0, 1),
                    "fats": round(row[2] or 0, 1),
                    "carbs": round(row[3] or 0, 1),
                    "meal_count": row[4] or 0,
                }
            return {"calories": 0, "proteins": 0, "fats": 0, "carbs": 0, "meal_count": 0}


# --- НАПОМИНАНИЯ О ПРИЁМАХ ПИЩИ ---

async def get_or_create_reminder(user_id: int) -> dict:
    async with _db() as db:
        async with db.execute(
            "SELECT breakfast_time, lunch_time, dinner_time, breakfast_enabled, lunch_enabled, dinner_enabled FROM meal_reminders WHERE user_id = ?",
            (user_id,)
        ) as cursor:
            row = await cursor.fetchone()
            if row:
                return {
                    "breakfast_time": row[0],
                    "lunch_time": row[1],
                    "dinner_time": row[2],
                    "breakfast_enabled": bool(row[3]),
                    "lunch_enabled": bool(row[4]),
                    "dinner_enabled": bool(row[5]),
                }
        await db.execute(
            "INSERT INTO meal_reminders (user_id) VALUES (?)",
            (user_id,)
        )
        await db.commit()
        return {
            "breakfast_time": "09:00",
            "lunch_time": "13:00",
            "dinner_time": "19:00",
            "breakfast_enabled": True,
            "lunch_enabled": True,
            "dinner_enabled": True,
        }


async def update_reminder_time(user_id: int, meal_type: str, new_time: str):
    column = f"{meal_type}_time"
    async with _db() as db:
        await db.execute(
            f"UPDATE meal_reminders SET {column} = ? WHERE user_id = ?",
            (new_time, user_id)
        )
        await db.commit()


async def toggle_reminder_meal(user_id: int, meal_type: str, enabled: bool):
    column = f"{meal_type}_enabled"
    async with _db() as db:
        await db.execute(
            f"UPDATE meal_reminders SET {column} = ? WHERE user_id = ?",
            (1 if enabled else 0, user_id)
        )
        await db.commit()


async def get_users_for_reminder(meal_type: str, current_hour: str) -> list:
    column_time = f"{meal_type}_time"
    column_enabled = f"{meal_type}_enabled"

    hour_start = f"{current_hour}:00"
    hour_end = f"{current_hour}:59"

    async with _db() as db:
        async with db.execute(
            f"""SELECT mr.user_id 
                FROM meal_reminders mr
                JOIN users u ON mr.user_id = u.user_id
                WHERE mr.{column_time} >= ?
                  AND mr.{column_time} <= ?
                  AND mr.{column_enabled} = 1
                  AND u.reminders_enabled = 1""",
            (hour_start, hour_end)
        ) as cursor:
            rows = await cursor.fetchall()
            return [row[0] for row in rows]


# --- ПРОФИЛИ ПОЛЬЗОВАТЕЛЕЙ И ЦЕЛИ ---

async def save_user_profile(user_id: int, weight: float, height: float, age: int,
                            gender: str, activity_level: str, goal_type: str,
                            target_weight: float = None, weigh_in_day: int = None):
    now = local_now().isoformat()
    async with _db() as db:
        async with db.execute("SELECT user_id FROM user_profiles WHERE user_id = ?", (user_id,)) as cursor:
            exists = await cursor.fetchone()

        if exists:
            await db.execute(
                """UPDATE user_profiles 
                   SET weight = ?, height = ?, age = ?, gender = ?, 
                       activity_level = ?, goal_type = ?, target_weight = ?, weigh_in_day = ?,
                       profile_completed = 1, updated_at = ?
                   WHERE user_id = ?""",
                (weight, height, age, gender, activity_level, goal_type,
                 target_weight, weigh_in_day, now, user_id)
            )
        else:
            await db.execute(
                """INSERT INTO user_profiles 
                   (user_id, weight, height, age, gender, activity_level, goal_type,
                    target_weight, weigh_in_day, profile_completed, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)""",
                (user_id, weight, height, age, gender, activity_level, goal_type,
                 target_weight, weigh_in_day, now, now)
            )
        await db.commit()


async def get_user_profile(user_id: int) -> dict | None:
    async with _db() as db:
        async with db.execute(
            """SELECT weight, height, age, gender, activity_level, goal_type, 
                      custom_calories, custom_proteins, custom_fats, custom_carbs, 
                      profile_completed, target_weight, weigh_in_day
               FROM user_profiles WHERE user_id = ?""",
            (user_id,)
        ) as cursor:
            row = await cursor.fetchone()
            if not row:
                return None
            return {
                "weight": row[0],
                "height": row[1],
                "age": row[2],
                "gender": row[3],
                "activity_level": row[4],
                "goal_type": row[5],
                "custom_calories": row[6],
                "custom_proteins": row[7],
                "custom_fats": row[8],
                "custom_carbs": row[9],
                "profile_completed": bool(row[10]),
                "target_weight": row[11],
                "weigh_in_day": row[12],
            }


async def update_goal_type(user_id: int, goal_type: str):
    now = local_now().isoformat()
    async with _db() as db:
        await db.execute(
            "UPDATE user_profiles SET goal_type = ?, updated_at = ? WHERE user_id = ?",
            (goal_type, now, user_id)
        )
        await db.commit()


async def get_users_with_completed_profiles() -> int:
    async with _db() as db:
        async with db.execute(
            "SELECT COUNT(*) FROM user_profiles WHERE profile_completed = 1"
        ) as cursor:
            row = await cursor.fetchone()
            return row[0] if row else 0


async def get_goal_distribution() -> dict:
    async with _db() as db:
        async with db.execute(
            """SELECT goal_type, COUNT(*) as count
               FROM user_profiles
               WHERE profile_completed = 1
               GROUP BY goal_type"""
        ) as cursor:
            rows = await cursor.fetchall()
            return {row[0]: row[1] for row in rows}


def calculate_daily_goals(weight: float, height: float, age: int,
                          gender: str, activity_level: str, goal_type: str) -> dict:
    if gender == "male":
        bmr = 10 * weight + 6.25 * height - 5 * age + 5
    else:
        bmr = 10 * weight + 6.25 * height - 5 * age - 161

    activity_multipliers = {
        "sedentary": 1.2,
        "light": 1.375,
        "moderate": 1.55,
        "active": 1.725,
        "very_active": 1.9,
    }

    multiplier = activity_multipliers.get(activity_level, 1.55)
    tdee = bmr * multiplier

    if goal_type == "weight_loss":
        calories = tdee * 0.8
        proteins = weight * 2.0
        fats = (calories * 0.25) / 9
        carbs = (calories - proteins * 4 - fats * 9) / 4
    elif goal_type == "weight_gain":
        calories = tdee * 1.15
        proteins = weight * 1.8
        fats = (calories * 0.25) / 9
        carbs = (calories - proteins * 4 - fats * 9) / 4
    elif goal_type == "keto":
        calories = tdee
        proteins = weight * 1.5
        fats = (calories * 0.70) / 9
        carbs = (calories * 0.05) / 4
    elif goal_type == "vegan":
        calories = tdee
        proteins = weight * 1.8
        fats = (calories * 0.25) / 9
        carbs = (calories - proteins * 4 - fats * 9) / 4
    else:
        calories = tdee
        proteins = weight * 1.6
        fats = (calories * 0.25) / 9
        carbs = (calories - proteins * 4 - fats * 9) / 4

    if carbs < 0:
        carbs = 0

    return {
        "calories": round(calories),
        "proteins": round(proteins, 1),
        "fats": round(fats, 1),
        "carbs": round(carbs, 1),
    }


# --- УЧЁТ ВЕСА ---

async def save_weight(user_id: int, weight: float):
    now = local_now()
    date_str = now.strftime("%Y-%m-%d")
    async with _db() as db:
        await db.execute(
            """INSERT INTO weight_log (user_id, date, weight, timestamp)
               VALUES (?, ?, ?, ?)""",
            (user_id, date_str, weight, now.isoformat())
        )
        await db.commit()


async def get_weight_history(user_id: int, limit: int = 10) -> list:
    async with _db() as db:
        async with db.execute(
            """SELECT date, weight, timestamp
               FROM weight_log
               WHERE user_id = ?
               ORDER BY date DESC, timestamp DESC
               LIMIT ?""",
            (user_id, limit)
        ) as cursor:
            rows = await cursor.fetchall()
            return [{"date": row[0], "weight": row[1], "timestamp": row[2]} for row in rows]


async def get_latest_weight(user_id: int) -> dict | None:
    history = await get_weight_history(user_id, limit=1)
    return history[0] if history else None


async def get_users_for_weigh_in(day_of_week: int) -> list:
    async with _db() as db:
        async with db.execute(
            """SELECT user_id FROM user_profiles
               WHERE weigh_in_day = ?
                 AND profile_completed = 1""",
            (day_of_week,)
        ) as cursor:
            rows = await cursor.fetchall()
            return [row[0] for row in rows]


# --- ТРЕНИРОВКИ (УЛУЧШЕННАЯ СИСТЕМА С СЕССИЯМИ) ---

WORKOUTS = {
    # КАРДИО
    "walking": {
        "category": "cardio",
        "name": "Ходьба",
        "emoji": "🚶",
        "met": 3.5,
        "input_type": "distance_time",
        "distance_unit": "km",
        "points_per_min": 0.5,
    },
    "running": {
        "category": "cardio",
        "name": "Бег",
        "emoji": "🏃",
        "met": 8.0,
        "input_type": "distance_time",
        "distance_unit": "km",
        "points_per_min": 0.5,
    },
    "cycling": {
        "category": "cardio",
        "name": "Велосипед",
        "emoji": "🚴",
        "met": 6.0,
        "input_type": "distance_time",
        "distance_unit": "km",
        "points_per_min": 0.5,
    },
    "swimming": {
        "category": "cardio",
        "name": "Плавание",
        "emoji": "🏊",
        "met": 7.0,
        "input_type": "distance_time",
        "distance_unit": "m",
        "points_per_min": 0.5,
    },
    # СИЛОВЫЕ (без веса)
    "pullups": {
        "category": "strength",
        "name": "Подтягивания",
        "emoji": "🤸",
        "input_type": "sets_reps",
        "points_per_min": 0.7,
    },
    "dips": {
        "category": "strength",
        "name": "Брусья",
        "emoji": "💪",
        "input_type": "sets_reps",
        "points_per_min": 0.7,
    },
    "pushups": {
        "category": "strength",
        "name": "Отжимания",
        "emoji": "🫸",
        "input_type": "sets_reps",
        "points_per_min": 0.7,
    },
    "squats": {
        "category": "strength",
        "name": "Приседания",
        "emoji": "🦵",
        "input_type": "sets_reps",
        "points_per_min": 0.7,
    },
    "crunches": {
        "category": "strength",
        "name": "Пресс",
        "emoji": "🔥",
        "input_type": "sets_reps",
        "points_per_min": 0.7,
    },
    # ВЫСОКОИНТЕНСИВНЫЕ
    "burpees": {
        "category": "hiit",
        "name": "Берпи",
        "emoji": "💥",
        "input_type": "sets_reps",
        "points_per_min": 1.0,
    },
    # СТАТИЧЕСКИЕ
    "plank": {
        "category": "strength",
        "name": "Планка",
        "emoji": "🧘",
        "input_type": "duration",
        "points_per_min": 0.7,
    },
}

CATEGORIES = {
    "cardio": {"name": "🏃 Кардио", "emoji": "🏃"},
    "strength": {"name": "💪 Силовые", "emoji": "💪"},
    "hiit": {"name": "💥 Высокоинтенсивные", "emoji": "💥"},
}


def calculate_workout_calories(exercise_type: str, duration_minutes: int, weight_kg: float,
                                distance_km: float = None, total_reps: int = None) -> float:
    """Рассчитывает сожжённые калории по типу упражнения."""
    workout = WORKOUTS.get(exercise_type)
    if not workout:
        return 0

    input_type = workout.get("input_type")

    if input_type == "distance_time":
        met = workout.get("met", 5.0)
        hours = duration_minutes / 60
        return round(met * weight_kg * hours, 1)

    elif input_type == "sets_reps":
        if total_reps:
            base = total_reps * 0.35
            if exercise_type == "burpees":
                base *= 2.0
            time_cal = duration_minutes * 0.5 if duration_minutes else 0
            return round(base + time_cal, 1)
        return round(duration_minutes * 3.0, 1)

    elif input_type == "duration":
        return round(duration_minutes * 4.0, 1)

    return 0


def calculate_workout_points(exercise_type: str, duration_minutes: int) -> int:
    """Рассчитывает баллы за тренировку по интенсивности."""
    workout = WORKOUTS.get(exercise_type)
    if not workout:
        return 0
    multiplier = workout.get("points_per_min", 0.5)
    points = int(duration_minutes * multiplier)
    return min(points, 90)


async def save_workout(user_id: int, exercise_type: str, duration_minutes: int,
                       calories_burned: float, session_id: str,
                       distance_km: float = None, distance_m: int = None,
                       sets: int = None, reps_json: str = None, total_reps: int = None):
    """Сохраняет запись о тренировке."""
    now = local_now()
    date_str = now.strftime("%Y-%m-%d")
    async with _db() as db:
        await db.execute(
            """INSERT INTO workouts 
               (user_id, session_id, workout_type, duration_minutes, calories_burned, date, timestamp,
                distance_km, distance_m, sets, reps_json, total_reps)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (user_id, session_id, exercise_type, duration_minutes, calories_burned, date_str, now.isoformat(),
             distance_km, distance_m, sets, reps_json, total_reps)
        )
        await db.commit()


async def get_calories_burned_today(user_id: int) -> float:
    """Возвращает суммарные сожжённые калории за сегодня."""
    date_str = local_now().strftime("%Y-%m-%d")
    async with _db() as db:
        async with db.execute(
            """SELECT COALESCE(SUM(calories_burned), 0) FROM workouts
               WHERE user_id = ? AND date = ?""",
            (user_id, date_str)
        ) as cursor:
            row = await cursor.fetchone()
            return round(row[0] if row else 0, 1)


async def get_workouts_count_today(user_id: int) -> int:
    """Считает количество уникальных сессий тренировок за сегодня."""
    date_str = local_now().strftime("%Y-%m-%d")
    async with _db() as db:
        async with db.execute(
            """SELECT COUNT(DISTINCT session_id) FROM workouts
               WHERE user_id = ? AND date = ? AND session_id != ''""",
            (user_id, date_str)
        ) as cursor:
            row = await cursor.fetchone()
            return row[0] if row else 0


async def get_session_summary(session_id: str) -> dict:
    """Возвращает сводку по сессии тренировки."""
    async with _db() as db:
        async with db.execute(
            """SELECT workout_type, duration_minutes, calories_burned, 
                      distance_km, distance_m, sets, total_reps, timestamp
               FROM workouts
               WHERE session_id = ?
               ORDER BY timestamp ASC""",
            (session_id,)
        ) as cursor:
            rows = await cursor.fetchall()
            
    exercises = []
    total_duration = 0
    total_calories = 0
    
    for row in rows:
        exercises.append({
            "workout_type": row[0],
            "duration_minutes": row[1],
            "calories_burned": row[2],
            "distance_km": row[3],
            "distance_m": row[4],
            "sets": row[5],
            "total_reps": row[6],
            "timestamp": row[7],
        })
        total_duration += row[1]
        total_calories += row[2]
    
    return {
        "exercises": exercises,
        "total_duration": total_duration,
        "total_calories": total_calories,
        "exercises_count": len(exercises),
    }


async def get_workout_sessions(user_id: int, limit: int = 10) -> list:
    """Возвращает историю тренировок, сгруппированную по сессиям."""
    async with _db() as db:
        async with db.execute(
            """SELECT DISTINCT session_id, date, 
                      SUM(duration_minutes) as total_duration,
                      SUM(calories_burned) as total_calories,
                      COUNT(*) as exercises_count
               FROM workouts
               WHERE user_id = ? AND session_id != ''
               GROUP BY session_id
               ORDER BY date DESC, MIN(timestamp) DESC
               LIMIT ?""",
            (user_id, limit)
        ) as cursor:
            rows = await cursor.fetchall()
    
    sessions = []
    for row in rows:
        session_id = row[0]
        date = row[1]
        total_duration = row[2]
        total_calories = row[3]
        exercises_count = row[4]
        
        # Получаем упражнения этой сессии
        async with _db() as db:
            async with db.execute(
                """SELECT workout_type, distance_km, distance_m, sets, total_reps
                   FROM workouts
                   WHERE session_id = ?
                   ORDER BY timestamp ASC""",
                (session_id,)
            ) as cursor:
                exercises = await cursor.fetchall()
        
        exercises_list = []
        for ex in exercises:
            exercises_list.append({
                "workout_type": ex[0],
                "distance_km": ex[1],
                "distance_m": ex[2],
                "sets": ex[3],
                "total_reps": ex[4],
            })
        
        sessions.append({
            "session_id": session_id,
            "date": date,
            "total_duration": total_duration,
            "total_calories": total_calories,
            "exercises_count": exercises_count,
            "exercises": exercises_list,
        })
    
    return sessions


# --- РЕКОРДЫ И ПРОГРЕСС ---

async def get_exercise_progress(user_id: int, exercise_type: str) -> dict:
    """Возвращает прогресс пользователя по конкретному упражнению."""
    async with _db() as db:
        async with db.execute(
            """SELECT COUNT(*), 
                      COALESCE(SUM(duration_minutes), 0),
                      COALESCE(SUM(calories_burned), 0)
               FROM workouts
               WHERE user_id = ? AND workout_type = ?""",
            (user_id, exercise_type)
        ) as cursor:
            row = await cursor.fetchone()
            total_workouts = row[0] or 0
            total_minutes = row[1] or 0
            total_calories = round(row[2] or 0, 1)

        record = {}

        if exercise_type in ["walking", "running", "cycling"]:
            async with db.execute(
                """SELECT MAX(distance_km) FROM workouts
                   WHERE user_id = ? AND workout_type = ? AND distance_km IS NOT NULL""",
                (user_id, exercise_type)
            ) as cursor:
                row = await cursor.fetchone()
                record["max_distance_km"] = row[0]

            async with db.execute(
                """SELECT MAX(distance_km / (duration_minutes / 60.0 / 60.0))
                   FROM workouts
                   WHERE user_id = ? AND workout_type = ? 
                     AND distance_km IS NOT NULL AND duration_minutes > 0""",
                (user_id, exercise_type)
            ) as cursor:
                row = await cursor.fetchone()
                record["max_speed_kmh"] = round(row[0], 1) if row and row[0] else None

        elif exercise_type == "swimming":
            async with db.execute(
                """SELECT MAX(distance_m) FROM workouts
                   WHERE user_id = ? AND workout_type = ? AND distance_m IS NOT NULL""",
                (user_id, exercise_type)
            ) as cursor:
                row = await cursor.fetchone()
                record["max_distance_m"] = row[0]

        elif exercise_type in ["pullups", "dips", "pushups", "squats", "crunches", "burpees"]:
            async with db.execute(
                """SELECT reps_json FROM workouts
                   WHERE user_id = ? AND workout_type = ? AND reps_json IS NOT NULL
                   ORDER BY timestamp DESC""",
                (user_id, exercise_type)
            ) as cursor:
                rows = await cursor.fetchall()
                max_reps_in_set = 0
                max_total_reps = 0
                for (rj,) in rows:
                    try:
                        reps_list = json.loads(rj)
                        if reps_list:
                            max_reps_in_set = max(max_reps_in_set, max(reps_list))
                            max_total_reps = max(max_total_reps, sum(reps_list))
                    except Exception:
                        pass
                record["max_reps_in_set"] = max_reps_in_set
                record["max_total_reps"] = max_total_reps

        elif exercise_type == "plank":
            async with db.execute(
                """SELECT MAX(duration_minutes) FROM workouts
                   WHERE user_id = ? AND workout_type = ?""",
                (user_id, exercise_type)
            ) as cursor:
                row = await cursor.fetchone()
                record["max_duration_min"] = row[0]

        async with db.execute(
            """SELECT COALESCE(SUM(duration_minutes), 0), COUNT(*)
               FROM workouts
               WHERE user_id = ? AND workout_type = ?
                 AND date >= date('now', 'localtime', '-7 days')""",
            (user_id, exercise_type)
        ) as cursor:
            row = await cursor.fetchone()
            record["week_minutes"] = row[0] or 0
            record["week_workouts"] = row[1] or 0

        return {
            "total_workouts": total_workouts,
            "total_minutes": total_minutes,
            "total_calories": total_calories,
            "record": record,
        }


async def check_and_update_record(user_id: int, exercise_type: str,
                                   distance_km: float = None, distance_m: int = None,
                                   duration_minutes: int = None, reps_list: list = None) -> dict:
    """Проверяет, побит ли рекорд."""
    result = {"new_record": False, "record_type": None, "record_value": None}

    progress = await get_exercise_progress(user_id, exercise_type)
    record = progress.get("record", {})

    if exercise_type in ["walking", "running", "cycling"] and distance_km:
        prev_max = record.get("max_distance_km") or 0
        if distance_km > prev_max and progress["total_workouts"] > 1:
            result = {"new_record": True, "record_type": "distance",
                     "record_value": f"{distance_km} км"}

    elif exercise_type == "swimming" and distance_m:
        prev_max = record.get("max_distance_m") or 0
        if distance_m > prev_max and progress["total_workouts"] > 1:
            result = {"new_record": True, "record_type": "distance",
                     "record_value": f"{distance_m} м"}

    elif exercise_type in ["pullups", "dips", "pushups", "squats", "crunches", "burpees"] and reps_list:
        prev_max = record.get("max_reps_in_set") or 0
        max_in_current = max(reps_list) if reps_list else 0
        if max_in_current > prev_max and progress["total_workouts"] > 1:
            result = {"new_record": True, "record_type": "reps",
                     "record_value": f"{max_in_current} раз"}

    elif exercise_type == "plank" and duration_minutes:
        prev_max = record.get("max_duration_min") or 0
        if duration_minutes > prev_max and progress["total_workouts"] > 1:
            result = {"new_record": True, "record_type": "duration",
                     "record_value": f"{duration_minutes} мин"}

    return result


# --- НЕДЕЛЬНАЯ СТАТИСТИКА ---

async def get_week_stats(user_id: int) -> dict:
    async with _db() as db:
        async with db.execute(
            """SELECT date,
                      SUM(calories) as calories,
                      SUM(proteins) as proteins,
                      SUM(fats) as fats,
                      SUM(carbs) as carbs,
                      COUNT(*) as meal_count
               FROM daily_meals
               WHERE user_id = ?
                 AND date >= date('now', 'localtime', '-7 days')
               GROUP BY date
               ORDER BY date DESC""",
            (user_id,)
        ) as cursor:
            daily_rows = await cursor.fetchall()

        if not daily_rows:
            return {
                "daily": [], "avg_calories": 0, "avg_proteins": 0,
                "avg_fats": 0, "avg_carbs": 0, "total_days": 0,
                "max_calories_day": None, "min_calories_day": None,
            }

        daily = []
        for row in daily_rows:
            daily.append({
                "date": row[0],
                "calories": round(row[1] or 0, 1),
                "proteins": round(row[2] or 0, 1),
                "fats": round(row[3] or 0, 1),
                "carbs": round(row[4] or 0, 1),
                "meal_count": row[5] or 0,
            })

        n = len(daily)
        avg_calories = round(sum(d["calories"] for d in daily) / n, 1)
        avg_proteins = round(sum(d["proteins"] for d in daily) / n, 1)
        avg_fats = round(sum(d["fats"] for d in daily) / n, 1)
        avg_carbs = round(sum(d["carbs"] for d in daily) / n, 1)

        max_day = max(daily, key=lambda d: d["calories"])
        min_day = min(daily, key=lambda d: d["calories"])

        return {
            "daily": daily, "avg_calories": avg_calories, "avg_proteins": avg_proteins,
            "avg_fats": avg_fats, "avg_carbs": avg_carbs, "total_days": n,
            "max_calories_day": max_day, "min_calories_day": min_day,
        }


async def get_weekly_top_dishes(user_id: int, limit: int = 5) -> list:
    async with _db() as db:
        async with db.execute(
            """SELECT meal_description
               FROM daily_meals
               WHERE user_id = ? AND date >= date('now', 'localtime', '-7 days')""",
            (user_id,)
        ) as cursor:
            rows = await cursor.fetchall()

    dish_counter = {}
    for (desc,) in rows:
        for dish in desc.split(","):
            dish = dish.strip()
            if dish:
                dish_counter[dish] = dish_counter.get(dish, 0) + 1

    sorted_dishes = sorted(dish_counter.items(), key=lambda x: x[1], reverse=True)
    return [{"name": name, "count": count} for name, count in sorted_dishes[:limit]]


# --- РАСШИРЕННАЯ СТАТИСТИКА ---

async def get_user_segments() -> dict:
    async with _db() as db:
        async with db.execute(
            "SELECT COUNT(*) FROM users WHERE last_seen_at >= datetime('now', 'localtime', '-3 days')"
        ) as cursor:
            active = (await cursor.fetchone())[0]

        async with db.execute(
            """SELECT COUNT(*) FROM users
               WHERE last_seen_at >= datetime('now', 'localtime', '-7 days')
                 AND last_seen_at < datetime('now', 'localtime', '-3 days')"""
        ) as cursor:
            medium = (await cursor.fetchone())[0]

        async with db.execute(
            """SELECT COUNT(*) FROM users
               WHERE last_seen_at >= datetime('now', 'localtime', '-30 days')
                 AND last_seen_at < datetime('now', 'localtime', '-7 days')"""
        ) as cursor:
            inactive = (await cursor.fetchone())[0]

        async with db.execute(
            "SELECT COUNT(*) FROM users WHERE last_seen_at < datetime('now', 'localtime', '-30 days')"
        ) as cursor:
            dead = (await cursor.fetchone())[0]

        async with db.execute(
            "SELECT COUNT(*) FROM users WHERE total_checks = 0"
        ) as cursor:
            zero_action = (await cursor.fetchone())[0]

        return {
            "active": active, "medium": medium, "inactive": inactive,
            "dead": dead, "zero_action": zero_action,
        }


async def get_users_by_segment(segment: str) -> list:
    async with _db() as db:
        if segment == "all":
            query = "SELECT user_id FROM users"
            params = ()
        elif segment == "active":
            query = "SELECT user_id FROM users WHERE last_seen_at >= datetime('now', 'localtime', '-3 days')"
            params = ()
        elif segment == "medium":
            query = """SELECT user_id FROM users
                       WHERE last_seen_at >= datetime('now', 'localtime', '-7 days')
                         AND last_seen_at < datetime('now', 'localtime', '-3 days')"""
            params = ()
        elif segment == "inactive":
            query = """SELECT user_id FROM users
                       WHERE last_seen_at >= datetime('now', 'localtime', '-30 days')
                         AND last_seen_at < datetime('now', 'localtime', '-7 days')"""
            params = ()
        elif segment == "dead":
            query = "SELECT user_id FROM users WHERE last_seen_at < datetime('now', 'localtime', '-30 days')"
            params = ()
        else:
            return []

        async with db.execute(query, params) as cursor:
            rows = await cursor.fetchall()
            return [row[0] for row in rows]


async def get_new_users_count() -> dict:
    async with _db() as db:
        async with db.execute(
            "SELECT COUNT(*) FROM users WHERE date(first_seen_at) = date('now', 'localtime')"
        ) as cursor:
            today = (await cursor.fetchone())[0]

        async with db.execute(
            "SELECT COUNT(*) FROM users WHERE first_seen_at >= datetime('now', 'localtime', '-7 days')"
        ) as cursor:
            week = (await cursor.fetchone())[0]

        async with db.execute(
            "SELECT COUNT(*) FROM users WHERE first_seen_at >= datetime('now', 'localtime', '-30 days')"
        ) as cursor:
            month = (await cursor.fetchone())[0]

        return {"today": today, "week": week, "month": month}


async def get_last_registered_user() -> dict | None:
    async with _db() as db:
        async with db.execute(
            """SELECT first_name, username, first_seen_at
               FROM users ORDER BY first_seen_at DESC LIMIT 1"""
        ) as cursor:
            row = await cursor.fetchone()
            if row:
                return {"first_name": row[0], "username": row[1], "first_seen_at": row[2]}
            return None


async def get_truly_dead_users(limit: int = 20) -> list:
    async with _db() as db:
        async with db.execute(
            """SELECT u.user_id, u.first_name, u.username, u.first_seen_at
               FROM users u
               LEFT JOIN user_actions ua ON u.user_id = ua.user_id
               WHERE ua.user_id IS NULL
               ORDER BY u.first_seen_at DESC
               LIMIT ?""",
            (limit,)
        ) as cursor:
            rows = await cursor.fetchall()
            return [
                {"user_id": row[0], "first_name": row[1], "username": row[2], "first_seen_at": row[3]}
                for row in rows
            ]


async def get_user_growth_by_days(days: int = 7) -> list:
    async with _db() as db:
        async with db.execute(
            """SELECT date(first_seen_at) as day, COUNT(*) as count
               FROM users
               WHERE first_seen_at >= datetime('now', 'localtime', '-{} days')
               GROUP BY day
               ORDER BY day""".format(days)
        ) as cursor:
            rows = await cursor.fetchall()
            return [{"date": row[0], "count": row[1]} for row in rows]


async def get_dau_wau_mau() -> dict:
    async with _db() as db:
        async with db.execute(
            "SELECT COUNT(DISTINCT user_id) FROM users WHERE date(last_seen_at) = date('now', 'localtime')"
        ) as cursor:
            dau = (await cursor.fetchone())[0]

        async with db.execute(
            "SELECT COUNT(DISTINCT user_id) FROM users WHERE last_seen_at >= datetime('now', 'localtime', '-7 days')"
        ) as cursor:
            wau = (await cursor.fetchone())[0]

        async with db.execute(
            "SELECT COUNT(DISTINCT user_id) FROM users WHERE last_seen_at >= datetime('now', 'localtime', '-30 days')"
        ) as cursor:
            mau = (await cursor.fetchone())[0]

        return {"dau": dau, "wau": wau, "mau": mau}


async def get_total_users() -> int:
    async with _db() as db:
        async with db.execute("SELECT COUNT(*) FROM users") as cursor:
            row = await cursor.fetchone()
            return row[0] if row else 0


async def get_total_checks() -> int:
    async with _db() as db:
        async with db.execute("SELECT COUNT(*) FROM checks") as cursor:
            row = await cursor.fetchone()
            return row[0] if row else 0


async def get_top_users(limit: int = 10):
    async with _db() as db:
        async with db.execute(
            "SELECT user_id, first_name, username, total_checks FROM users ORDER BY total_checks DESC LIMIT ?",
            (limit,)
        ) as cursor:
            return await cursor.fetchall()


async def get_user_stats(user_id: int) -> dict:
    async with _db() as db:
        async with db.execute(
            """SELECT first_name, username, first_seen_at, last_seen_at, total_checks, subscription_status
               FROM users WHERE user_id = ?""",
            (user_id,)
        ) as cursor:
            row = await cursor.fetchone()
            if not row:
                return {}
            return {
                "first_name": row[0], "username": row[1],
                "first_seen_at": row[2], "last_seen_at": row[3],
                "total_checks": row[4], "subscription_status": row[5],
            }


# --- ПОИСК ПОЛЬЗОВАТЕЛЕЙ ---

async def find_user_by_id(user_id: int) -> dict | None:
    async with _db() as db:
        async with db.execute(
            """SELECT user_id, first_name, username, first_seen_at, last_seen_at, total_checks
               FROM users WHERE user_id = ?""",
            (user_id,)
        ) as cursor:
            row = await cursor.fetchone()
            if not row:
                return None
            return {
                "user_id": row[0], "first_name": row[1], "username": row[2],
                "first_seen_at": row[3], "last_seen_at": row[4], "total_checks": row[5],
            }


async def find_users_by_query(query: str, limit: int = 10) -> list:
    query_clean = query.lstrip("@").strip()
    if not query_clean:
        return []

    async with _db() as db:
        async with db.execute(
            """SELECT user_id, first_name, username, first_seen_at, last_seen_at, total_checks
               FROM users
               WHERE username LIKE ? OR first_name LIKE ?
               ORDER BY last_seen_at DESC
               LIMIT ?""",
            (f"%{query_clean}%", f"%{query_clean}%", limit)
        ) as cursor:
            rows = await cursor.fetchall()
            return [
                {
                    "user_id": row[0], "first_name": row[1], "username": row[2],
                    "first_seen_at": row[3], "last_seen_at": row[4], "total_checks": row[5],
                }
                for row in rows
            ]


# --- УЧЁТ ВСЕХ ДЕЙСТВИЙ ---

async def log_user_action(user_id: int, action_type: str, success: bool = True, metadata: str = None):
    now = local_now().isoformat()
    try:
        async with _db() as db:
            await db.execute(
                """INSERT INTO user_actions (user_id, action_type, timestamp, success, metadata)
                   VALUES (?, ?, ?, ?, ?)""",
                (user_id, action_type, now, 1 if success else 0, metadata)
            )
            await db.commit()
    except Exception as e:
        logger.error(f"Ошибка логирования действия {action_type}: {e}")


async def get_actions_stats() -> dict:
    async with _db() as db:
        async with db.execute(
            """SELECT action_type, COUNT(*) as count
               FROM user_actions
               GROUP BY action_type
               ORDER BY count DESC"""
        ) as cursor:
            rows = await cursor.fetchall()
            return {row[0]: row[1] for row in rows}


async def get_total_actions() -> int:
    async with _db() as db:
        async with db.execute("SELECT COUNT(*) FROM user_actions") as cursor:
            row = await cursor.fetchone()
            return row[0] if row else 0


async def get_users_with_any_actions() -> int:
    async with _db() as db:
        async with db.execute(
            "SELECT COUNT(DISTINCT user_id) FROM user_actions"
        ) as cursor:
            row = await cursor.fetchone()
            return row[0] if row else 0


# --- РАССЫЛКИ ---

async def save_broadcast(admin_id: int, segment: str, recipients_count: int,
                         delivered_count: int, failed_count: int,
                         message_text: str, has_photo: bool, duration_seconds: int):
    now = local_now().isoformat()
    async with _db() as db:
        await db.execute(
            """INSERT INTO broadcasts
               (admin_id, segment, recipients_count, delivered_count, failed_count,
                message_text, has_photo, sent_at, duration_seconds)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (admin_id, segment, recipients_count, delivered_count, failed_count,
             message_text, 1 if has_photo else 0, now, duration_seconds)
        )
        await db.commit()


async def get_broadcasts_history(limit: int = 10) -> list:
    async with _db() as db:
        async with db.execute(
            """SELECT id, segment, recipients_count, delivered_count, failed_count,
                      message_text, has_photo, sent_at, duration_seconds
               FROM broadcasts
               ORDER BY sent_at DESC
               LIMIT ?""",
            (limit,)
        ) as cursor:
            rows = await cursor.fetchall()
            return [
                {
                    "id": row[0], "segment": row[1], "recipients_count": row[2],
                    "delivered_count": row[3], "failed_count": row[4],
                    "message_text": row[5], "has_photo": bool(row[6]),
                    "sent_at": row[7], "duration_seconds": row[8],
                }
                for row in rows
            ]


# --- СИСТЕМА БАЛЛОВ И УРОВНЕЙ ---

LEVELS = [
    {"level": 1, "name": "Новичок", "emoji": "🌱", "min_points": 0},
    {"level": 2, "name": "Ходок", "emoji": "🚶", "min_points": 500},
    {"level": 3, "name": "Бегун", "emoji": "🏃", "min_points": 1500},
    {"level": 4, "name": "Спортсмен", "emoji": "🤸", "min_points": 4000},
    {"level": 5, "name": "Атлет", "emoji": "🏋️", "min_points": 8000},
    {"level": 6, "name": "Чемпион", "emoji": "🏆", "min_points": 15000},
    {"level": 7, "name": "Мастер", "emoji": "💎", "min_points": 30000},
    {"level": 8, "name": "Гуру", "emoji": "🧘", "min_points": 60000},
    {"level": 9, "name": "Легенда", "emoji": "👑", "min_points": 100000},
    {"level": 10, "name": "Божество", "emoji": "⚡", "min_points": 250000},
]

ACHIEVEMENTS = {
    "first_action": {"name": "Первый шаг", "emoji": "👣", "desc": "Первое действие в боте"},
    "first_weigh_in": {"name": "Первое взвешивание", "emoji": "⚖️", "desc": "Первая запись веса"},
    "first_workout": {"name": "Первая тренировка", "emoji": "💪", "desc": "Первая тренировка"},
    "profile_completed": {"name": "Профиль настроен", "emoji": "👤", "desc": "Заполнен профиль"},
    "reminders_on": {"name": "Под контролем", "emoji": "⏰", "desc": "Включены напоминания"},
    "streak_7": {"name": "Неделя подряд", "emoji": "🔥", "desc": "7 дней активности"},
    "streak_14": {"name": "Две недели", "emoji": "🔥", "desc": "14 дней активности"},
    "streak_30": {"name": "Месяц подряд", "emoji": "💪", "desc": "30 дней активности"},
    "streak_60": {"name": "Два месяца", "emoji": "💪", "desc": "60 дней активности"},
    "streak_100": {"name": "Сотня дней", "emoji": "🏅", "desc": "100 дней активности"},
    "streak_180": {"name": "Полгода", "emoji": "🎖️", "desc": "180 дней активности"},
    "streak_365": {"name": "Год с ботом", "emoji": "🏆", "desc": "365 дней активности"},
    "level_3": {"name": "Бегун", "emoji": "🏃", "desc": "Достигнут уровень 3"},
    "level_5": {"name": "Атлет", "emoji": "🏋️", "desc": "Достигнут уровень 5"},
    "level_7": {"name": "Мастер", "emoji": "💎", "desc": "Достигнут уровень 7"},
    "level_10": {"name": "Божество", "emoji": "⚡", "desc": "Достигнут уровень 10"},
    "weight_loss_5": {"name": "Минус 5", "emoji": "📉", "desc": "Сбросил 5 кг"},
    "weight_loss_10": {"name": "Минус 10", "emoji": "📉", "desc": "Сбросил 10 кг"},
    "workouts_10": {"name": "10 тренировок", "emoji": "🏅", "desc": "10 тренировок записано"},
    "workouts_50": {"name": "50 тренировок", "emoji": "🎖️", "desc": "50 тренировок записано"},
}

STREAK_REWARDS = {
    7: 50, 14: 150, 30: 300, 60: 700,
    100: 1500, 180: 3500, 365: 8000,
}

DAILY_LIMITS = {
    "meal_logged": 30,
}

ONE_TIME_ACTIONS = {
    "profile_completed",
    "reminders_on",
    "first_weigh_in_bonus",
}


async def get_or_create_points(user_id: int) -> dict:
    async with _db() as db:
        async with db.execute(
            "SELECT total_points, current_streak, longest_streak, last_action_date, level FROM user_points WHERE user_id = ?",
            (user_id,)
        ) as cursor:
            row = await cursor.fetchone()
            if row:
                return {
                    "total_points": row[0], "current_streak": row[1],
                    "longest_streak": row[2], "last_action_date": row[3], "level": row[4],
                }
        await db.execute(
            "INSERT INTO user_points (user_id, total_points, current_streak, longest_streak, level) VALUES (?, 0, 0, 0, 1)",
            (user_id,)
        )
        await db.commit()
        return {
            "total_points": 0, "current_streak": 0,
            "longest_streak": 0, "last_action_date": None, "level": 1,
        }


async def get_today_earned(user_id: int, action_type: str) -> int:
    today = local_now().strftime("%Y-%m-%d")
    async with _db() as db:
        async with db.execute(
            """SELECT COALESCE(SUM(points), 0) FROM points_history
               WHERE user_id = ? AND action_type = ? AND date(timestamp) = ?""",
            (user_id, action_type, today)
        ) as cursor:
            row = await cursor.fetchone()
            return row[0] if row else 0


async def has_action_today(user_id: int, action_type: str) -> bool:
    today = local_now().strftime("%Y-%m-%d")
    async with _db() as db:
        async with db.execute(
            """SELECT COUNT(*) FROM points_history
               WHERE user_id = ? AND action_type = ? AND date(timestamp) = ?""",
            (user_id, action_type, today)
        ) as cursor:
            row = await cursor.fetchone()
            return (row[0] if row else 0) > 0


async def has_action_ever(user_id: int, action_type: str) -> bool:
    async with _db() as db:
        async with db.execute(
            "SELECT COUNT(*) FROM points_history WHERE user_id = ? AND action_type = ?",
            (user_id, action_type)
        ) as cursor:
            row = await cursor.fetchone()
            return (row[0] if row else 0) > 0


async def count_meals_today(user_id: int) -> int:
    today = local_now().strftime("%Y-%m-%d")
    async with _db() as db:
        async with db.execute(
            """SELECT COUNT(*) FROM points_history
               WHERE user_id = ? AND action_type = 'meal_logged' AND date(timestamp) = ?""",
            (user_id, today)
        ) as cursor:
            row = await cursor.fetchone()
            return row[0] if row else 0


async def add_points(user_id: int, points: int, action_type: str, description: str = ""):
    now = local_now()
    today = now.strftime("%Y-%m-%d")

    async with _db() as db:
        await db.execute(
            """INSERT INTO points_history (user_id, action_type, points, description, timestamp)
               VALUES (?, ?, ?, ?, ?)""",
            (user_id, action_type, points, description, now.isoformat())
        )
        await db.execute(
            """UPDATE user_points 
               SET total_points = total_points + ?, last_action_date = ?
               WHERE user_id = ?""",
            (points, today, user_id)
        )
        await db.commit()


async def update_level(user_id: int, new_level: int):
    async with _db() as db:
        await db.execute(
            "UPDATE user_points SET level = ? WHERE user_id = ?",
            (new_level, user_id)
        )
        await db.commit()


async def update_streak(user_id: int, new_streak: int, new_longest: int):
    today = local_now().strftime("%Y-%m-%d")
    async with _db() as db:
        await db.execute(
            """UPDATE user_points 
               SET current_streak = ?, longest_streak = ?, last_action_date = ?
               WHERE user_id = ?""",
            (new_streak, new_longest, today, user_id)
        )
        await db.commit()


async def get_user_achievements(user_id: int) -> list:
    async with _db() as db:
        async with db.execute(
            "SELECT achievement_code, earned_at FROM user_achievements WHERE user_id = ?",
            (user_id,)
        ) as cursor:
            rows = await cursor.fetchall()
            return [{"code": row[0], "earned_at": row[1]} for row in rows]


async def grant_achievement(user_id: int, code: str) -> bool:
    async with _db() as db:
        try:
            await db.execute(
                "INSERT INTO user_achievements (user_id, achievement_code, earned_at) VALUES (?, ?, ?)",
                (user_id, code, local_now().isoformat())
            )
            await db.commit()
            return True
        except aiosqlite.IntegrityError:
            return False


def get_level_for_points(total_points: int) -> dict:
    current_level = LEVELS[0]
    next_level = None

    for lvl in LEVELS:
        if total_points >= lvl["min_points"]:
            current_level = lvl
        elif next_level is None:
            next_level = lvl
            break

    return {
        "current": current_level,
        "next": next_level,
        "points_to_next": (next_level["min_points"] - total_points) if next_level else 0,
    }


async def award_points(user_id: int, action_type: str, points: int, description: str = "") -> dict:
    result = {
        "awarded": False, "points": 0, "reason": "",
        "total_points": 0, "level_up": False, "new_level": None,
        "new_achievements": [], "streak_bonus": False,
    }

    if action_type in ONE_TIME_ACTIONS:
        if await has_action_ever(user_id, action_type):
            result["reason"] = "already_earned"
            return result

    if action_type in DAILY_LIMITS:
        today_earned = await get_today_earned(user_id, action_type)
        if today_earned >= DAILY_LIMITS[action_type]:
            result["reason"] = "daily_limit"
            return result
        available = DAILY_LIMITS[action_type] - today_earned
        points = min(points, available)

    if action_type == "first_meal_of_day":
        if await has_action_today(user_id, "first_meal_of_day"):
            result["reason"] = "already_today"
            return result

    if action_type == "perfect_day":
        if await has_action_today(user_id, "perfect_day"):
            result["reason"] = "already_today"
            return result

    if action_type == "weekly_weigh_in":
        week_ago = (local_now() - timedelta(days=7)).isoformat()
        async with _db() as db:
            async with db.execute(
                """SELECT COUNT(*) FROM points_history
                   WHERE user_id = ? AND action_type = 'weekly_weigh_in' AND timestamp > ?""",
                (user_id, week_ago)
            ) as cursor:
                row = await cursor.fetchone()
                if row and row[0] > 0:
                    result["reason"] = "already_this_week"
                    return result

    await add_points(user_id, points, action_type, description)
    result["awarded"] = True
    result["points"] = points

    points_data = await get_or_create_points(user_id)
    result["total_points"] = points_data["total_points"]

    streak_result = await _update_streak_on_action(user_id, points_data)
    if streak_result.get("streak_updated"):
        result["current_streak"] = streak_result["current_streak"]

    level_info = get_level_for_points(points_data["total_points"])
    if level_info["current"]["level"] > points_data["level"]:
        await update_level(user_id, level_info["current"]["level"])
        result["level_up"] = True
        result["new_level"] = level_info["current"]
        level_achievements = {3: "level_3", 5: "level_5", 7: "level_7", 10: "level_10"}
        if level_info["current"]["level"] in level_achievements:
            code = level_achievements[level_info["current"]["level"]]
            if await grant_achievement(user_id, code):
                result["new_achievements"].append(code)

    new_achievements = await _check_achievements(user_id, action_type, points_data)
    result["new_achievements"].extend(new_achievements)

    return result


async def _update_streak_on_action(user_id: int, points_data: dict) -> dict:
    today = local_now().strftime("%Y-%m-%d")
    last_date = points_data.get("last_action_date")
    current_streak = points_data.get("current_streak", 0)
    longest_streak = points_data.get("longest_streak", 0)

    result = {"streak_updated": False, "current_streak": current_streak}

    if last_date == today:
        return result

    yesterday = (local_now() - timedelta(days=1)).strftime("%Y-%m-%d")

    if last_date == yesterday:
        new_streak = current_streak + 1
    else:
        new_streak = 1

    new_longest = max(longest_streak, new_streak)
    await update_streak(user_id, new_streak, new_longest)

    result["streak_updated"] = True
    result["current_streak"] = new_streak
    result["longest_streak"] = new_longest

    return result


async def _check_achievements(user_id: int, action_type: str, points_data: dict) -> list:
    new_achievements = []

    if action_type not in ONE_TIME_ACTIONS:
        if await grant_achievement(user_id, "first_action"):
            new_achievements.append("first_action")

    if action_type == "weight_logged":
        if await grant_achievement(user_id, "first_weigh_in"):
            new_achievements.append("first_weigh_in")

    if action_type == "workout_logged":
        if await grant_achievement(user_id, "first_workout"):
            new_achievements.append("first_workout")
        async with _db() as db:
            async with db.execute(
                "SELECT COUNT(*) FROM workouts WHERE user_id = ?", (user_id,)
            ) as cursor:
                row = await cursor.fetchone()
                count = row[0] if row else 0
                if count >= 10 and await grant_achievement(user_id, "workouts_10"):
                    new_achievements.append("workouts_10")
                if count >= 50 and await grant_achievement(user_id, "workouts_50"):
                    new_achievements.append("workouts_50")

    if action_type == "profile_completed":
        if await grant_achievement(user_id, "profile_completed"):
            new_achievements.append("profile_completed")

    if action_type == "reminders_on":
        if await grant_achievement(user_id, "reminders_on"):
            new_achievements.append("reminders_on")

    profile = await get_user_profile(user_id)
    if profile and profile.get("target_weight") and profile.get("goal_type") == "weight_loss":
        latest = await get_latest_weight(user_id)
        if latest:
            start_weight = profile["weight"]
            current = latest["weight"]
            lost = start_weight - current
            if lost >= 5 and await grant_achievement(user_id, "weight_loss_5"):
                new_achievements.append("weight_loss_5")
            if lost >= 10 and await grant_achievement(user_id, "weight_loss_10"):
                new_achievements.append("weight_loss_10")

    return new_achievements


async def check_and_update_all_streaks():
    today = local_now().strftime("%Y-%m-%d")
    yesterday = (local_now() - timedelta(days=1)).strftime("%Y-%m-%d")

    async with _db() as db:
        async with db.execute(
            """SELECT user_id, current_streak, longest_streak, last_action_date 
               FROM user_points WHERE current_streak > 0"""
        ) as cursor:
            rows = await cursor.fetchall()

        broken = 0
        for row in rows:
            user_id, current_streak, longest_streak, last_date = row
            if last_date == yesterday:
                continue
            elif last_date and last_date < yesterday:
                new_longest = max(longest_streak, current_streak)
                await db.execute(
                    """UPDATE user_points 
                       SET current_streak = 0, longest_streak = ?
                       WHERE user_id = ?""",
                    (new_longest, user_id)
                )
                broken += 1

        await db.commit()

    logger.info(f"🔥 Проверка серий: прервано {broken} серий")
    return broken


async def award_streak_bonus(user_id: int, streak: int) -> dict:
    result = {"awarded": False, "points": 0, "achievement": None}

    if streak not in STREAK_REWARDS:
        return result

    achievement_code = f"streak_{streak}"
    if await has_action_ever(user_id, f"streak_bonus_{streak}"):
        return result

    points = STREAK_REWARDS[streak]
    await add_points(user_id, points, f"streak_bonus_{streak}", f"Бонус за серию {streak} дней")

    if await grant_achievement(user_id, achievement_code):
        result["achievement"] = achievement_code

    result["awarded"] = True
    result["points"] = points
    return result


async def get_points_history(user_id: int, limit: int = 20) -> list:
    async with _db() as db:
        async with db.execute(
            """SELECT action_type, points, description, timestamp
               FROM points_history
               WHERE user_id = ?
               ORDER BY timestamp DESC
               LIMIT ?""",
            (user_id, limit)
        ) as cursor:
            rows = await cursor.fetchall()
            return [
                {
                    "action_type": row[0], "points": row[1],
                    "description": row[2], "timestamp": row[3],
                }
                for row in rows
            ]


# --- ИСТОРИЯ ПИТАНИЯ ДЛЯ РЕКОМЕНДАЦИЙ ---

async def get_week_meals_history(user_id: int) -> list:
    """Возвращает все приёмы пищи за последние 7 дней для анализа."""
    async with _db() as db:
        async with db.execute(
            """SELECT date, meal_description, calories, proteins, fats, carbs, timestamp
               FROM daily_meals
               WHERE user_id = ? AND date >= date('now', 'localtime', '-7 days')
               ORDER BY timestamp DESC""",
            (user_id,)
        ) as cursor:
            rows = await cursor.fetchall()
            return [
                {
                    "date": row[0],
                    "meal_description": row[1],
                    "calories": row[2],
                    "proteins": row[3],
                    "fats": row[4],
                    "carbs": row[5],
                    "timestamp": row[6],
                }
                for row in rows
            ]


async def count_menu_generations_today(user_id: int) -> int:
    """Считает, сколько раз сегодня генерировали меню (для будущих лимитов)."""
    today = local_now().strftime("%Y-%m-%d")
    async with _db() as db:
        async with db.execute(
            """SELECT COUNT(*) FROM points_history
               WHERE user_id = ? AND action_type = 'menu_generated' AND date(timestamp) = ?""",
            (user_id, today)
        ) as cursor:
            row = await cursor.fetchone()
            return row[0] if row else 0

# --- ЛИМИТ ИИ-ЗАПРОСОВ ---

async def consume_ai_request(user_id: int, limit: int | None = None) -> tuple[bool, int]:
    """Списывает один ИИ-запрос. Возвращает (разрешено, осталось сегодня)."""
    if limit is None:
        from config import AI_DAILY_LIMIT
        limit = AI_DAILY_LIMIT
    today = local_today()
    async with _db() as db:
        async with db.execute(
            "SELECT requests FROM ai_daily_usage WHERE user_id = ? AND date = ?",
            (user_id, today),
        ) as cursor:
            row = await cursor.fetchone()
        used = row[0] if row else 0
        if used >= limit:
            return False, 0
        if row is None:
            await db.execute(
                "INSERT INTO ai_daily_usage (user_id, date, requests) VALUES (?, ?, 1)",
                (user_id, today),
            )
        else:
            await db.execute(
                "UPDATE ai_daily_usage SET requests = requests + 1 WHERE user_id = ? AND date = ?",
                (user_id, today),
            )
        await db.commit()
        return True, limit - used - 1

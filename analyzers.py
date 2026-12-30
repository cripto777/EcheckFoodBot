"""Локальная логика анализа: поиск E-кодов, ингредиентов, парсинг ответов ИИ."""

import re
import logging
from datetime import datetime
from config import load_main_db, load_learned_db, load_bad_ingredients_db, LEARNED_DB_PATH, atomic_json_save

logger = logging.getLogger(__name__)

# --- ЗАГРУЗКА БАЗ В ПАМЯТЬ ---
MAIN_DB = load_main_db()
LEARNED_DB = load_learned_db()
BAD_INGREDIENTS_DB = load_bad_ingredients_db()
E_DB = {**LEARNED_DB, **MAIN_DB}  # Объединённая база для поиска


def find_e_additives_in_text(text: str) -> tuple:
    """Ищет E-коды в тексте.
    Возвращает (found_main, found_learned, unknown_codes).
    """
    matches = re.findall(r"\b[eе]\s?(\d{3,4})\b", text, re.IGNORECASE)

    found_main = []
    found_learned = []
    unknown_codes = []
    seen_codes = set()

    for match in matches:
        e_code = f"E{match.upper()}"
        if e_code in seen_codes:
            continue
        seen_codes.add(e_code)

        if e_code in MAIN_DB:
            found_main.append({"code": e_code, "info": MAIN_DB[e_code]})
        elif e_code in LEARNED_DB:
            found_learned.append({"code": e_code, "info": LEARNED_DB[e_code]})
        else:
            unknown_codes.append(e_code)

    return found_main, found_learned, unknown_codes


def find_bad_ingredients_in_text(text: str) -> list:
    """Ищет вредные ингредиенты по названиям (для напитков и продуктов)."""
    text_lower = text.lower()
    found = []
    seen_keys = set()

    for key, info in BAD_INGREDIENTS_DB.items():
        if key in text_lower and key not in seen_keys:
            seen_keys.add(key)
            found.append({"keyword": key, "info": info})

    return found


def parse_unknown_additives(text: str, valid_codes: list) -> list:
    """Парсит блок неизвестных добавок из ответа ИИ.
    Принимает ТОЛЬКО коды из valid_codes — защита от галлюцинаций.
    """
    result = []
    valid_set = set(valid_codes)

    pattern = r"🆕\s*\*?\*?Неизвестные добавки[:\s]*\*?\*?\s*\n(.*?)(?=\n✅|\n⚠️\s*\*?Дисклеймер|\Z)"
    match = re.search(pattern, text, re.DOTALL | re.IGNORECASE)
    if not match:
        return result

    block = match.group(1)
    for line in block.split("\n"):
        line = line.strip().lstrip("- ").strip()
        if not line:
            continue
        parts = [p.strip() for p in line.split("|")]
        if len(parts) >= 4:
            code = parts[0].upper()
            if re.match(r"^E\d{3,4}$", code) and code in valid_set:
                result.append({
                    "code": code,
                    "name": parts[1],
                    "danger": parts[2],
                    "description": parts[3],
                })
            elif re.match(r"^E\d{3,4}$", code):
                logger.warning(f"🚫 Отброшена галлюцинация ИИ: {code} (нет в OCR-тексте)")

    return result


def save_learned_additives(additives: list) -> int:
    """Сохраняет новые добавки в learned_additives.json.
    Возвращает количество добавленных записей.
    """
    global LEARNED_DB, E_DB
    added_count = 0

    for item in additives:
        code = item["code"]
        if code in MAIN_DB or code in LEARNED_DB:
            continue
        LEARNED_DB[code] = {
            "name": item["name"],
            "danger": item["danger"],
            "description": item["description"],
            "learned_at": datetime.now().isoformat(),
        }
        E_DB[code] = LEARNED_DB[code]
        added_count += 1

    if added_count > 0:
        atomic_json_save(LEARNED_DB_PATH, LEARNED_DB)
        logger.info(f"📚 Сохранено {added_count} новых добавок в learned_additives.json")

    return added_count
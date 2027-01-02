"""Работа с OpenRouter API: OCR, анализ этикеток, анализ блюд, генерация меню."""

import logging
import json
import re
import aiohttp
from config import OPENROUTER_API_KEY, MODEL_NAME

logger = logging.getLogger(__name__)

# Используемая модель
MODEL = MODEL_NAME  # модель со зрением — для фото этикеток и блюд
MODEL_TEXT = "qwen/qwen-2.5-72b-instruct"


async def _call_openrouter(messages: list, model: str = MODEL, max_tokens: int = 2000, temperature: float = 0.3) -> str | None:
    """Универсальная функция вызова OpenRouter API."""
    if not OPENROUTER_API_KEY:
        logger.error("OPENROUTER_API_KEY не установлен")
        return None

    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(
                "https://openrouter.ai/api/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {OPENROUTER_API_KEY}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": model,
                    "messages": messages,
                    "temperature": temperature,
                    "max_tokens": max_tokens,
                },
                timeout=aiohttp.ClientTimeout(total=60),
            ) as resp:
                if resp.status != 200:
                    error_text = await resp.text()
                    logger.error(f"Ошибка OpenRouter API: {resp.status} - {error_text}")
                    return None

                data = await resp.json()
                return data["choices"][0]["message"]["content"]
    except Exception as e:
        logger.error(f"Ошибка вызова OpenRouter: {e}", exc_info=True)
        return None


async def extract_text_with_ai(image_bytes: bytes) -> str | None:
    """Извлекает текст с фото этикетки."""
    import base64
    base64_image = base64.b64encode(image_bytes).decode("utf-8")

    messages = [
        {
            "role": "user",
            "content": [
                {
                    "type": "text",
                    "text": "Извлеки ВЕСЬ текст с этого изображения этикетки продукта. "
                            "Верни ТОЛЬКО распознанный текст, без комментариев и пояснений. "
                            "Сохраняй исходный язык текста.",
                },
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:image/jpeg;base64,{base64_image}"},
                },
            ],
        }
    ]

    return await _call_openrouter(messages, model=MODEL, max_tokens=1500, temperature=0.1)


async def analyze_label_with_ai(ocr_text: str, local_report: str, unknown_codes: list) -> str:
    """Анализирует состав продукта с помощью ИИ."""
    unknown_codes_str = ", ".join(unknown_codes) if unknown_codes else "нет"

    system_prompt = (
        "Ты — эксперт-нутрициолог. Анализируй состав продукта и давай чёткие рекомендации.\n\n"
        "ПРАВИЛА:\n"
        "1. Используй Markdown-разметку для Telegram\n"
        "2. Будь конкретным и кратким\n"
        "3. Если продукт безопасен — скажи об этом прямо\n"
        "4. Если есть риски — укажи их чётко\n"
        "5. Учитывай уже проведённый локальный анализ\n"
        "6. Для неизвестных E-кодов давай обоснованную оценку\n\n"
        "ФОРМАТ ОТВЕТА:\n"
        "🟢/🟡/🔴 **Вердикт:** [один из трёх]\n\n"
        "**Анализ состава:**\n[краткий разбор]\n\n"
        "**Рекомендация:**\n[практический совет]"
    )

    user_prompt = (
        f"РАСПОЗНАННЫЙ ТЕКСТ ЭТИКЕТКИ:\n{ocr_text}\n\n"
        f"ЛОКАЛЬНЫЙ АНАЛИЗ:\n{local_report}\n\n"
        f"НЕИЗВЕСТНЫЕ E-КОДЫ ДЛЯ ОЦЕНКИ: {unknown_codes_str}\n\n"
        "Дай финальный анализ и рекомендацию."
    )

    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]

    result = await _call_openrouter(messages, model=MODEL_TEXT, max_tokens=1500, temperature=0.3)
    return result if result else "❌ Не удалось проанализировать. Попробуйте ещё раз."


async def analyze_meal_with_ai(image_bytes: bytes, clarifications: str = None) -> dict | None:
    """Анализирует блюдо по фото."""
    import base64
    base64_image = base64.b64encode(image_bytes).decode("utf-8")

    clarification_text = f"\nУТОЧНЕНИЯ ОТ ПОЛЬЗОВАТЕЛЯ: {clarifications}" if clarifications else ""

    messages = [
        {
            "role": "system",
            "content": (
                "Ты — профессиональный нутрициолог. Анализируй блюдо на фото и возвращай СТРОГО JSON.\n\n"
                "ФОРМАТ JSON:\n"
                "{\n"
                '  "dishes": [\n'
                '    {"name": "название блюда", "weight_g": число, "glycemic_index": число или null}\n'
                "  ],\n"
                '  "total": {\n'
                '    "calories": число,\n'
                '    "proteins": число,\n'
                '    "fats": число,\n'
                '    "carbs": число,\n'
                '    "glycemic_load": число или null\n'
                "  },\n"
                '  "vitamins_minerals": "краткий список ключевых витаминов и минералов",\n'
                '  "glycemic_comment": "краткий комментарий о влиянии на сахар в крови",\n'
                '  "confidence": "high/medium/low"\n'
                "}\n\n"
                "ПРАВИЛА:\n"
                "1. Все числа — реалистичные оценки стандартной порции\n"
                "2. Гликемический индекс — для каждого блюда (0-100)\n"
                "3. Гликемическая нагрузка — общая для всего приёма\n"
                "4. Витамины — только ключевые, кратко\n"
                "5. Отвечай ТОЛЬКО валидным JSON, без дополнительного текста"
            ),
        },
        {
            "role": "user",
            "content": [
                {
                    "type": "text",
                    "text": f"Проанализируй блюдо на фото.{clarification_text}",
                },
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:image/jpeg;base64,{base64_image}"},
                },
            ],
        },
    ]

    result = await _call_openrouter(messages, model=MODEL, max_tokens=1500, temperature=0.3)
    if not result:
        return None

    try:
        json_match = re.search(r"\{[\s\S]*\}", result)
        if not json_match:
            logger.error("Не удалось извлечь JSON из ответа")
            return None
        return json.loads(json_match.group(0))
    except Exception as e:
        logger.error(f"Ошибка парсинга JSON: {e}")
        return None


async def analyze_meal_from_text(description: str) -> dict | None:
    """Анализирует блюдо по текстовому описанию."""
    messages = [
        {
            "role": "system",
            "content": (
                "Ты — профессиональный нутрициолог. Анализируй описание блюда и возвращай СТРОГО JSON.\n\n"
                "ФОРМАТ JSON:\n"
                "{\n"
                '  "dishes": [\n'
                '    {"name": "название блюда", "weight_g": число, "glycemic_index": число или null}\n'
                "  ],\n"
                '  "total": {\n'
                '    "calories": число,\n'
                '    "proteins": число,\n'
                '    "fats": число,\n'
                '    "carbs": число,\n'
                '    "glycemic_load": число или null\n'
                "  },\n"
                '  "vitamins_minerals": "краткий список ключевых витаминов и минералов",\n'
                '  "glycemic_comment": "краткий комментарий о влиянии на сахар в крови",\n'
                '  "confidence": "high/medium/low"\n'
                "}\n\n"
                "Если вес не указан — оцени стандартную порцию. Отвечай ТОЛЬКО валидным JSON."
            ),
        },
        {
            "role": "user",
            "content": f"Проанализируй: {description}",
        },
    ]

    result = await _call_openrouter(messages, model=MODEL_TEXT, max_tokens=1500, temperature=0.3)
    if not result:
        return None

    try:
        json_match = re.search(r"\{[\s\S]*\}", result)
        if not json_match:
            logger.error("Не удалось извлечь JSON из ответа")
            return None
        return json.loads(json_match.group(0))
    except Exception as e:
        logger.error(f"Ошибка парсинга JSON: {e}")
        return None


async def generate_personalized_menu(profile: dict, meals_history: list, personal_goals: dict) -> dict | None:
    """Генерирует персональное меню на завтра на основе истории и цели пользователя."""
    if not OPENROUTER_API_KEY:
        logger.error("OPENROUTER_API_KEY не установлен")
        return None

    # Формируем краткую историю питания (только последние 3 дня)
    history_text = ""
    if meals_history:
        days = {}
        for meal in meals_history:
            date = meal["date"]
            if date not in days:
                days[date] = []
            days[date].append(meal)

        sorted_days = sorted(days.keys(), reverse=True)[:3]  # Только 3 дня
        for day in sorted_days:
            day_meals = days[day]
            meals_list = ", ".join([m["meal_description"][:50] for m in day_meals])  # Ограничиваем длину
            total_cal = sum(m["calories"] for m in day_meals)
            history_text += f"{day}: {meals_list} ({total_cal:.0f} ккал)\n"
    else:
        history_text = "Нет данных"

    goal_type = profile.get("goal_type", "maintenance")
    goal_names = {
        "maintenance": "поддержание веса",
        "weight_loss": "похудение",
        "weight_gain": "набор массы",
        "keto": "кето-диета",
        "vegan": "веганство",
    }
    goal_name = goal_names.get(goal_type, "поддержание веса")

    system_prompt = """Ты — нутрициолог. Составь меню на завтра.

ДАННЫЕ:
Пол: {gender}, Возраст: {age}, Вес: {weight} кг, Рост: {height} см
Цель: {goal}
Целевые КБЖУ: {cal} ккал, Б:{p}г, Ж:{f}г, У:{c}г

ИСТОРИЯ ПИТАНИЯ:
{history}

ТРЕБОВАНИЯ:
1. 5 приёмов: Завтрак, Перекус, Обед, Полдник, Ужин
2. Для каждого: время (ЧЧ:ММ), 2-3 блюда с весом, КБЖУ
3. Общее КБЖУ ≈ целевым (±10%)
4. Не повторяй блюда из истории
5. Блюда простые и реалистичные
6. Учитывай цель "{goal}"

ФОРМАТ JSON:
{{
  "analysis": "2-3 предложения: что хорошо/плохо в питании",
  "menu": [
    {{"meal": "Завтрак", "time": "08:00", "dishes": ["Овсянка 250г", "Банан"], "calories": 450, "proteins": 15, "fats": 18, "carbs": 60}},
    {{"meal": "Перекус", "time": "11:00", "dishes": [...], "calories": ..., "proteins": ..., "fats": ..., "carbs": ...}},
    {{"meal": "Обед", "time": "13:30", "dishes": [...], "calories": ..., "proteins": ..., "fats": ..., "carbs": ...}},
    {{"meal": "Полдник", "time": "16:00", "dishes": [...], "calories": ..., "proteins": ..., "fats": ..., "carbs": ...}},
    {{"meal": "Ужин", "time": "19:00", "dishes": [...], "calories": ..., "proteins": ..., "fats": ..., "carbs": ...}}
  ],
  "total": {{"calories": ..., "proteins": ..., "fats": ..., "carbs": ...}},
  "tip": "2-3 предложения: персональный совет"
}}

ВАЖНО: Только валидный JSON, без текста."""

    # Подставляем значения
    system_prompt = system_prompt.format(
        gender=profile.get('gender', 'не указан'),
        age=profile.get('age', 'не указан'),
        weight=profile.get('weight', 'не указан'),
        height=profile.get('height', 'не указан'),
        goal=goal_name,
        cal=personal_goals["calories"],
        p=personal_goals["proteins"],
        f=personal_goals["fats"],
        c=personal_goals["carbs"],
        history=history_text
    )

    user_prompt = "Составь меню."

    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(
                "https://openrouter.ai/api/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {OPENROUTER_API_KEY}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": MODEL_TEXT,
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                    "temperature": 0.7,
                    "max_tokens": 1200,
                },
                timeout=aiohttp.ClientTimeout(total=60),
            ) as resp:
                if resp.status != 200:
                    error_text = await resp.text()
                    logger.error(f"Ошибка API: {resp.status} - {error_text}")
                    return None

                data = await resp.json()
                content = data["choices"][0]["message"]["content"]

                json_match = re.search(r"\{[\s\S]*\}", content)
                if not json_match:
                    logger.error(f"Не удалось извлечь JSON. Ответ: {content[:200]}")
                    return None

                menu_data = json.loads(json_match.group(0))
                return menu_data

    except Exception as e:
        logger.error(f"Ошибка генерации меню: {e}", exc_info=True)
        return None
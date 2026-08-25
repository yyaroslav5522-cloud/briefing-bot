# -*- coding: utf-8 -*-
"""Понимание фразы: «завтра в три встреча с бухгалтером на час» -> структура.

Основной путь — нейросеть (GigaChat или YandexGPT). Если она выключена или
недоступна, работает запасной разбор правилами: он покрывает простые фразы и
не даёт боту онеметь.

Результат всегда один и тот же словарь:
    kind:         "task" | "event" | "unclear"
    title:        текст задачи или встречи
    date:         "ГГГГ-ММ-ДД" или None
    time:         "ЧЧ:ММ" или None
    duration_min: int или None
    list:         имя списка TickTick или None
    priority:     "нет" | "низкий" | "средний" | "высокий" | None
    question:     что переспросить, если kind == "unclear"
    source:       "нейросеть" | "правила"
"""
from __future__ import annotations

import json
import re
import time as time_module
import uuid
from datetime import date, datetime, timedelta

import requests

import settings

TIMEOUT = 30

WEEKDAYS = {
    "понедельник": 0, "вторник": 1, "среда": 2, "среду": 2, "четверг": 3,
    "пятница": 4, "пятницу": 4, "суббота": 5, "субботу": 5, "воскресенье": 6,
}

EVENT_WORDS = ("встреча", "встречу", "созвон", "созвониться", "приём", "прием",
               "совещание", "планёрка", "планерка", "тренировка", "поездка", "запись к")
PRIORITY_WORDS = {"срочно": "высокий", "важно": "высокий", "высокий": "высокий",
                  "средний": "средний", "низкий": "низкий", "не срочно": "низкий"}

SYSTEM_PROMPT = """Ты разбираешь короткие фразы владельца сети барбершопов на русском языке
и превращаешь их в структуру для календаря или списка задач.

Отвечай ТОЛЬКО одним объектом JSON, без пояснений и без markdown.

Поля:
  kind: "event" если это встреча, приём, созвон, тренировка — то, что занимает
        конкретное время в календаре. "task" если это дело, которое надо
        сделать. "question" если человек не поручает, а СПРАШИВАЕТ о своих
        делах. "unclear" если из фразы непонятно главное.
  ask:  только при kind = "question", одно из:
        "day"   — что у меня сегодня/завтра/в четверг (дела и встречи дня)
        "board" — что по проекту или списку (например «что по Чио Чио»)
        "free"  — когда я свободен, свободные окна
        "find"  — когда конкретное событие («во сколько встреча с бухгалтером»)
  query: только при ask = "find" или "board" — что именно искать: название
         события или название списка.
  title: короткое название, с заглавной буквы, без слов "напомни", "добавь".
  date: "ГГГГ-ММ-ДД" или null, если срок не назван.
  time: "ЧЧ:ММ" в 24-часовом формате или null.
  duration_min: длительность события в минутах, целое число, или null.
  list: один из списков пользователя, если он явно следует из смысла, иначе null.
  priority: "высокий", "средний", "низкий" или null.
  question: если kind = "unclear" — один короткий вопрос по-русски, что уточнить.
            Иначе null.

Правила:
  Вопрос отличается от поручения: «что у меня сегодня» — вопрос,
  «завтра встреча в 15» — поручение. Сомневаешься — это поручение.
  Для события время обязательно. Если время не названо — kind = "unclear".
  Для задачи время не обязательно.
  "в три", "в 3" при разговоре о делах означает 15:00, а не 3 ночи.
  "утром" = 09:00, "днём" = 14:00, "вечером" = 19:00, если точнее не сказано.
  Если длительность не названа, для события ставь null."""


# --------------------------------------------------------------------------
# Нейросеть
# --------------------------------------------------------------------------

_giga_token = {"value": "", "until": 0.0}


def _gigachat_token() -> str:
    if _giga_token["value"] and time_module.time() < _giga_token["until"] - 60:
        return _giga_token["value"]
    response = requests.post(
        "https://ngw.devices.sberbank.ru:9443/api/v2/oauth",
        headers={"Authorization": f"Basic {settings.GIGACHAT_AUTH_KEY}",
                 "RqUID": str(uuid.uuid4()),
                 "Content-Type": "application/x-www-form-urlencoded"},
        data={"scope": settings.GIGACHAT_SCOPE},
        timeout=TIMEOUT,
    )
    response.raise_for_status()
    payload = response.json()
    _giga_token["value"] = payload["access_token"]
    _giga_token["until"] = payload.get("expires_at", 0) / 1000 or time_module.time() + 1500
    return _giga_token["value"]


def _ask_gigachat(user_prompt: str) -> str:
    response = requests.post(
        "https://gigachat.devices.sberbank.ru/api/v1/chat/completions",
        headers={"Authorization": f"Bearer {_gigachat_token()}",
                 "Content-Type": "application/json"},
        json={"model": settings.GIGACHAT_MODEL,
              "temperature": 0.1,
              "messages": [{"role": "system", "content": SYSTEM_PROMPT},
                           {"role": "user", "content": user_prompt}]},
        timeout=TIMEOUT,
    )
    response.raise_for_status()
    return response.json()["choices"][0]["message"]["content"]


def _ask_yandex(user_prompt: str) -> str:
    response = requests.post(
        "https://llm.api.cloud.yandex.net/foundationModels/v1/completion",
        headers={"Authorization": f"Api-Key {settings.YANDEX_API_KEY}",
                 "Content-Type": "application/json"},
        json={"modelUri": f"gpt://{settings.YANDEX_FOLDER_ID}/{settings.YANDEX_MODEL}/latest",
              "completionOptions": {"temperature": 0.1, "maxTokens": 500},
              "messages": [{"role": "system", "text": SYSTEM_PROMPT},
                           {"role": "user", "text": user_prompt}]},
        timeout=TIMEOUT,
    )
    response.raise_for_status()
    return response.json()["result"]["alternatives"][0]["message"]["text"]


def _extract_json(raw: str):
    """Модель иногда оборачивает ответ в ```json — вытаскиваем объект."""
    if not raw:
        return None
    match = re.search(r"\{.*\}", raw, re.S)
    if not match:
        return None
    try:
        parsed = json.loads(match.group(0))
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        return None


# --------------------------------------------------------------------------
# Запасной разбор правилами
# --------------------------------------------------------------------------

QUESTION_MARKERS = ("что у меня", "что на сегодня", "что сегодня", "что завтра",
                    "что по ", "какие задачи", "какие дела", "какие встречи",
                    "когда я свободен", "когда свободен", "свободное время",
                    "свободные окна", "есть окна", "во сколько", "когда ",
                    "покажи", "статус ", "как дела с ", "что там по ")

FREE_MARKERS = ("свободен", "свободное время", "свободн", "окна", "окно")
BOARD_MARKERS = ("что по ", "как дела с ", "статус ", "что там по ")


def _detect_question(lowered: str, result: dict) -> bool:
    """Отличает вопрос от поручения. Возвращает True, если это вопрос."""
    stripped = lowered.strip()
    # Фраза, начинающаяся со «что», почти всегда вопрос: поручения так
    # не формулируют. Остальное ловим по характерным оборотам.
    looks_like = (stripped.endswith("?")
                  or stripped.startswith("что ")
                  or any(m in lowered for m in QUESTION_MARKERS))
    if not looks_like:
        return False

    result["kind"] = "question"
    if any(m in lowered for m in FREE_MARKERS):
        result["ask"] = "free"
    elif any(m in lowered for m in BOARD_MARKERS):
        result["ask"] = "board"
        for marker in BOARD_MARKERS:
            if marker in lowered:
                result["query"] = lowered.split(marker, 1)[1].strip(" ?.!").strip()
                break
    elif "во сколько" in lowered or stripped.startswith("когда "):
        result["ask"] = "find"
        for marker in ("во сколько", "когда"):
            if marker in lowered:
                result["query"] = lowered.split(marker, 1)[1].strip(" ?.!").strip()
                break
    else:
        result["ask"] = "day"
    return True


def _rule_based(text: str, today: date) -> dict:
    lowered = " " + text.lower().replace("ё", "е") + " "
    result = {"kind": "task", "title": text.strip(), "date": None, "time": None,
              "duration_min": None, "list": None, "priority": None,
              "ask": None, "query": None,
              "question": None, "source": "правила"}

    # --- дата ---
    when = None
    if "послезавтра" in lowered:
        when = today + timedelta(days=2)
    elif "завтра" in lowered:
        when = today + timedelta(days=1)
    elif "сегодня" in lowered:
        when = today
    else:
        for name, index in WEEKDAYS.items():
            if f" {name}" in lowered:
                ahead = (index - today.weekday()) % 7 or 7
                when = today + timedelta(days=ahead)
                break
    match = re.search(r"\b(\d{1,2})[.\s](\d{1,2})(?:[.\s](\d{2,4}))?\b", lowered)
    if when is None and match:
        day, month = int(match.group(1)), int(match.group(2))
        year = int(match.group(3) or today.year)
        if year < 100:
            year += 2000
        try:
            when = date(year, month, day)
        except ValueError:
            when = None
    if when:
        result["date"] = when.isoformat()

    # --- вопрос или поручение ---
    if _detect_question(lowered, result):
        return result

    # --- время ---
    match = re.search(r"\bв\s+(\d{1,2})[:.](\d{2})", lowered)
    if match:
        hour, minute = int(match.group(1)), int(match.group(2))
    else:
        match = re.search(r"\bв\s+(\d{1,2})\b", lowered)
        hour = int(match.group(1)) if match else None
        minute = 0
    if hour is None:
        if "утром" in lowered:
            hour, minute = 9, 0
        elif "днем" in lowered:
            hour, minute = 14, 0
        elif "вечером" in lowered:
            hour, minute = 19, 0
    if hour is not None:
        if hour < 8:
            hour += 12  # «в три» про дела — это 15:00
        if 0 <= hour <= 23:
            result["time"] = f"{hour:02d}:{minute:02d}"

    # --- длительность ---
    match = re.search(r"на\s+(\d{1,3})\s*(мин|час)", lowered)
    if match:
        value = int(match.group(1))
        result["duration_min"] = value if match.group(2) == "мин" else value * 60
    elif "на час" in lowered:
        result["duration_min"] = 60
    elif "на полчаса" in lowered:
        result["duration_min"] = 30

    # --- вид ---
    if any(word in lowered for word in EVENT_WORDS):
        result["kind"] = "event" if result["time"] else "unclear"
        if result["kind"] == "unclear":
            result["question"] = "Во сколько? Для календаря нужно время."

    # --- приоритет ---
    for word, level in PRIORITY_WORDS.items():
        if word in lowered:
            result["priority"] = level
            break

    result["title"] = _clean_title(text)
    return result


FILLER = (r"напомни(?:ть)?", r"добав(?:ь|ить)", r"поставь", r"создай", r"запиши",
          r"нужно", r"надо", r"задача", r"пожалуйста", r"мне")
TIME_JUNK = (
    r"\bпослезавтра\b", r"\bзавтра\b", r"\bсегодня\b",
    r"\bв\s+\d{1,2}[:.]\d{2}\b", r"\bв\s+\d{1,2}\b",
    r"\bна\s+\d{1,3}\s*(?:мин\w*|час\w*)\b", r"\bна\s+час\b", r"\bна\s+полчаса\b",
    r"\bдо\s+\d{1,2}[.\s]\d{1,2}(?:[.\s]\d{2,4})?\b",
    r"\b\d{1,2}[.\s]\d{1,2}(?:[.\s]\d{2,4})?\b",
    r"\bутром\b", r"\bднем\b", r"\bднём\b", r"\bвечером\b",
    r"\bсрочно\b", r"\bне\s+срочно\b", r"\bважно\b",
    r"\bчисла\b",
)


def _clean_title(text: str) -> str:
    """Убирает из названия то, что уже разобрано в отдельные поля.

    Это запасной путь: с нейросетью название приходит чистым сразу. Здесь
    задача скромнее — чтобы в TickTick не попало «завтра в 15 встреча».
    """
    cleaned = text
    for pattern in TIME_JUNK:
        cleaned = re.sub(pattern, " ", cleaned, flags=re.I)
    for name in WEEKDAYS:
        cleaned = re.sub(rf"\bв\s+{name}\b|\b{name}\b", " ", cleaned, flags=re.I)
    for pattern in FILLER:
        cleaned = re.sub(rf"\b{pattern}\b", " ", cleaned, flags=re.I)
    cleaned = re.sub(r"\s*[:,–—-]\s*$", "", " ".join(cleaned.split())).strip(" :,-–—")
    if not cleaned:
        return text.strip()
    return cleaned[0].upper() + cleaned[1:]


# --------------------------------------------------------------------------
# Точка входа
# --------------------------------------------------------------------------

def understand(text: str, today: date, lists=None, previous=None) -> dict:
    """Разбирает фразу. previous — прошлый разбор, если это правка."""
    fallback = _rule_based(text, today)

    if settings.LLM_PROVIDER == "off":
        return fallback

    context = [f"Сегодня {today.isoformat()}, день недели — {today.weekday() + 1}."]
    if lists:
        context.append("Списки пользователя: " + ", ".join(lists) + ".")
    if previous:
        context.append("Пользователь правит прошлый разбор: "
                       + json.dumps(previous, ensure_ascii=False))
    context.append(f"Фраза: {text}")
    prompt = "\n".join(context)

    try:
        if settings.LLM_PROVIDER == "gigachat":
            raw = _ask_gigachat(prompt)
        elif settings.LLM_PROVIDER == "yandexgpt":
            raw = _ask_yandex(prompt)
        else:
            return fallback
    except Exception as exc:
        fallback["source"] = f"правила (нейросеть недоступна: {type(exc).__name__})"
        return fallback

    parsed = _extract_json(raw)
    if not parsed or (not parsed.get("title") and parsed.get("kind") != "question"):
        fallback["source"] = "правила (нейросеть ответила невнятно)"
        return fallback

    parsed.setdefault("kind", "task")
    for field in ("date", "time", "duration_min", "list", "priority", "question",
                  "ask", "query"):
        parsed.setdefault(field, None)
    if parsed["kind"] == "question" and not parsed.get("ask"):
        parsed["ask"] = "day"
    parsed["source"] = "нейросеть"
    return parsed


def to_moment(day_text, time_text, today: date):
    """Собирает дату и время в один момент. Второе значение — «весь день»."""
    if not day_text:
        return None, True
    try:
        day = date.fromisoformat(day_text)
    except (TypeError, ValueError):
        return None, True
    if not time_text:
        return datetime.combine(day, datetime.min.time(), tzinfo=settings.TIMEZONE), True
    try:
        hour, minute = (int(part) for part in str(time_text).split(":")[:2])
    except (TypeError, ValueError):
        return datetime.combine(day, datetime.min.time(), tzinfo=settings.TIMEZONE), True
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=settings.TIMEZONE), False

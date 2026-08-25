# -*- coding: utf-8 -*-
"""Настройки бота. Всё из .env рядом или из переменных окружения.

Секретов в коде нет. Этот репозиторий публичный — .env в него не попадает.
"""
import os
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
STATE_FILE = ROOT / "bot_state.json"


def _load_dotenv() -> None:
    env_file = ROOT / ".env"
    if not env_file.exists():
        return
    for raw in env_file.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv()


def get(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def get_bool(name: str, default: bool = False) -> bool:
    value = get(name, "").lower()
    return value in ("1", "true", "yes", "on", "да") if value else default


TIMEZONE = ZoneInfo(get("TIMEZONE", "Europe/Moscow"))

# --- Telegram ------------------------------------------------------------
TELEGRAM_BOT_TOKEN = get("TELEGRAM_BOT_TOKEN")
# Бот отвечает только этому человеку. Пустое значение = отвечать всем,
# чего делать не стоит: чужой человек сможет писать в ваши задачи.
ALLOWED_CHAT_ID = get("TELEGRAM_CHAT_ID")

# --- TickTick ------------------------------------------------------------
TICKTICK_ACCESS_TOKEN = get("TICKTICK_ACCESS_TOKEN")
TICKTICK_BASE = "https://api.ticktick.com/open/v1"
# Куда класть задачу, если из фразы непонятно
DEFAULT_LIST = get("DEFAULT_LIST", "Личное")

# --- iCloud --------------------------------------------------------------
ICLOUD_USERNAME = get("ICLOUD_USERNAME")
ICLOUD_APP_PASSWORD = get("ICLOUD_APP_PASSWORD")
# Имя календаря, куда писать события. Пусто — первый доступный на запись.
ICLOUD_TARGET_CALENDAR = get("ICLOUD_TARGET_CALENDAR")
DEFAULT_EVENT_MINUTES = int(get("DEFAULT_EVENT_MINUTES", "60"))


# --- Что бот считает вашими рабочими списками ----------------------------

def norm_name(name: str) -> str:
    """Ключ для сравнения названий: только буквы и цифры, без эмодзи."""
    return "".join(ch for ch in (name or "").lower() if ch.isalnum())


# Списки, о которых бот рассказывает, отвечая «что на сегодня».
FOCUS_LISTS = [s.strip() for s in get(
    "FOCUS_LISTS", "Личное, Чио Чио, Спорт-Здоровье, Армия"
).split(",") if s.strip()]
FOCUS_KEYS = {norm_name(s) for s in FOCUS_LISTS}

# Списки, которые не запрашиваются вообще.
NEVER_READ_LISTS = [s.strip() for s in get("NEVER_READ_LISTS", "Пароли").split(",") if s.strip()]
NEVER_READ_KEYS = {norm_name(s) for s in NEVER_READ_LISTS}

# Доска: список и колонка «в работе» — то, что бот показывает первым,
# когда вы спрашиваете «что по Чио Чио».
BOARD_LIST = get("BOARD_LIST", "Чио Чио")
BOARD_KEY = norm_name(BOARD_LIST)
BOARD_COLUMN = get("BOARD_COLUMN", "В работе")
BOARD_COLUMN_KEY = norm_name(BOARD_COLUMN)

# Границы дня для расчёта свободных окон
DAY_START = get("DAY_START", "09:00")
DAY_END = get("DAY_END", "21:00")
FREE_WINDOW_MIN = int(get("FREE_WINDOW_MIN", "60"))

# --- Нейросеть -----------------------------------------------------------
# gigachat | yandexgpt | off
LLM_PROVIDER = get("LLM_PROVIDER", "gigachat").lower()

GIGACHAT_AUTH_KEY = get("GIGACHAT_AUTH_KEY")      # строка Authorization key
GIGACHAT_SCOPE = get("GIGACHAT_SCOPE", "GIGACHAT_API_PERS")
GIGACHAT_MODEL = get("GIGACHAT_MODEL", "GigaChat")

YANDEX_API_KEY = get("YANDEX_API_KEY")
YANDEX_FOLDER_ID = get("YANDEX_FOLDER_ID")
YANDEX_MODEL = get("YANDEX_MODEL", "yandexgpt-lite")

# --- Голосовые (выключено) ----------------------------------------------
# Пока вы диктуете текст клавиатурой телефона, распознавание не нужно.
# Включается одной строкой: VOICE_ENABLED=true и ключ выбранного сервиса.
VOICE_ENABLED = get_bool("VOICE_ENABLED", False)
VOICE_PROVIDER = get("VOICE_PROVIDER", "yandex").lower()
YANDEX_STT_KEY = get("YANDEX_STT_KEY")
SALUTE_AUTH_KEY = get("SALUTE_AUTH_KEY")

# --- Поведение -----------------------------------------------------------
POLL_TIMEOUT = int(get("POLL_TIMEOUT", "30"))
LOG_LEVEL = get("LOG_LEVEL", "INFO").upper()

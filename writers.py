# -*- coding: utf-8 -*-
"""Запись наружу: задача в TickTick, событие в календарь iCloud.

Каждая функция возвращает (успех, человеческое объяснение). Исключения
наружу не выбрасываются: бот должен уметь сказать «не получилось, потому
что…», а не молча упасть.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta

import requests

import cache
import settings

TIMEOUT = 25

PRIORITY_BY_NAME = {"нет": 0, "низкий": 1, "средний": 3, "высокий": 5}
PRIORITY_NAME = {0: "нет", 1: "низкий", 3: "средний", 5: "высокий"}


# --------------------------------------------------------------------------
# TickTick
# --------------------------------------------------------------------------

def _ticktick_headers() -> dict:
    return {"Authorization": f"Bearer {settings.TICKTICK_ACCESS_TOKEN}",
            "Content-Type": "application/json"}


def norm(name: str) -> str:
    return "".join(ch for ch in (name or "").lower() if ch.isalnum())


PROJECTS_TTL = 600   # список списков меняется редко


def projects_raw() -> list:
    """Список проектов TickTick. Держим в памяти десять минут."""
    saved = cache.get("projects", PROJECTS_TTL)
    if saved is not None:
        return saved
    try:
        response = requests.get(f"{settings.TICKTICK_BASE}/project",
                                headers=_ticktick_headers(), timeout=TIMEOUT)
        if response.status_code != 200:
            return []
        return cache.put("projects", [p for p in response.json() if p.get("id")])
    except (requests.RequestException, ValueError):
        return []


def list_projects() -> dict:
    """{нормализованное имя: id}. Пустой словарь при ошибке."""
    return {norm(p.get("name", "")): p.get("id") for p in projects_raw()}


def project_names() -> list:
    """Настоящие названия списков — их показываем нейросети."""
    return [p.get("name", "") for p in projects_raw() if p.get("name")]


def _ticktick_moment(moment: datetime) -> str:
    """TickTick принимает время в формате 2026-08-25T09:00:00+0000."""
    return moment.astimezone(settings.TIMEZONE).strftime("%Y-%m-%dT%H:%M:%S%z")


def create_task(title: str, list_name: str = "", due=None,
                all_day: bool = True, priority: int = 0, note: str = ""):
    if not settings.TICKTICK_ACCESS_TOKEN:
        return False, "нет токена TickTick"

    payload = {"title": title.strip()}
    if note:
        payload["desc"] = note
    if priority:
        payload["priority"] = priority
    if due is not None:
        payload["dueDate"] = _ticktick_moment(due)
        payload["isAllDay"] = bool(all_day)
        payload["timeZone"] = str(settings.TIMEZONE)

    wanted = norm(list_name or settings.DEFAULT_LIST)
    projects = list_projects()
    if wanted and wanted in projects:
        payload["projectId"] = projects[wanted]

    try:
        response = requests.post(f"{settings.TICKTICK_BASE}/task", headers=_ticktick_headers(),
                                 json=payload, timeout=TIMEOUT)
    except requests.RequestException as exc:
        return False, f"TickTick не ответил ({type(exc).__name__})"

    if response.status_code == 401:
        return False, "TickTick не принял токен — он протух, нужен новый"
    if response.status_code != 200:
        return False, f"TickTick вернул код {response.status_code}: {response.text[:150]}"

    cache.clear()   # чтобы вопрос «что сегодня» сразу увидел новую задачу
    where = list_name if wanted in projects else "Входящие"
    return True, f"Задача создана в «{where}»"


# --------------------------------------------------------------------------
# Календарь iCloud
# --------------------------------------------------------------------------

def _ics(title: str, start: datetime, end: datetime, note: str = "") -> str:
    """Минимальный ICS. Пишем руками: одна библиотека вместо двух."""
    def stamp(moment: datetime) -> str:
        return moment.astimezone(settings.TIMEZONE).strftime("%Y%m%dT%H%M%S")

    def escape(text: str) -> str:
        return (text or "").replace("\\", "\\\\").replace(";", r"\;").replace(",", r"\,").replace("\n", r"\n")

    tz = str(settings.TIMEZONE)
    uid = f"{uuid.uuid4()}@briefing-bot"
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//briefing-bot//RU",
        "CALSCALE:GREGORIAN",
        "BEGIN:VEVENT",
        f"UID:{uid}",
        f"DTSTAMP:{datetime.now(settings.TIMEZONE).strftime('%Y%m%dT%H%M%SZ')}",
        f"DTSTART;TZID={tz}:{stamp(start)}",
        f"DTEND;TZID={tz}:{stamp(end)}",
        f"SUMMARY:{escape(title)}",
    ]
    if note:
        lines.append(f"DESCRIPTION:{escape(note)}")
    lines += ["END:VEVENT", "END:VCALENDAR"]
    return "\r\n".join(lines) + "\r\n"


def create_event(title: str, start: datetime, minutes: int = 0, note: str = ""):
    if not settings.ICLOUD_USERNAME or not settings.ICLOUD_APP_PASSWORD:
        return False, "нет Apple ID или пароля приложения"

    minutes = minutes or settings.DEFAULT_EVENT_MINUTES
    end = start + timedelta(minutes=minutes)

    try:
        import caldav
    except ImportError:
        return False, "не установлена библиотека caldav"

    try:
        client = caldav.DAVClient(url="https://caldav.icloud.com/",
                                  username=settings.ICLOUD_USERNAME,
                                  password=settings.ICLOUD_APP_PASSWORD)
        # Библиотека caldav внутри использует niquests, а тот сначала пробует
        # HTTP/3 поверх QUIC — это UDP, и у многих хостингов порт закрыт.
        # Попытка падает с SSLError, не откатываясь на обычный TLS. Запрещаем.
        try:
            import niquests
            client.session.mount("https://", niquests.adapters.HTTPAdapter(disable_http3=True))
        except Exception:
            pass
        calendars = client.principal().calendars()
    except Exception as exc:
        text = str(exc)
        if "401" in text or "Unauthorized" in text:
            return False, "Apple не принял пароль приложения — нужен новый"
        return False, f"не удалось подключиться к iCloud ({type(exc).__name__})"

    if not calendars:
        return False, "в iCloud не найдено ни одного календаря"

    target = calendars[0]
    if settings.ICLOUD_TARGET_CALENDAR:
        wanted = norm(settings.ICLOUD_TARGET_CALENDAR)
        for calendar in calendars:
            try:
                if norm(str(calendar.name or "")) == wanted:
                    target = calendar
                    break
            except Exception:
                continue

    try:
        target.save_event(_ics(title, start, end, note))
    except Exception as exc:
        return False, f"календарь не принял событие ({type(exc).__name__})"

    cache.clear()   # чтобы вопрос про день сразу увидел новую встречу
    try:
        where = str(target.name or "календарь")
    except Exception:
        where = "календарь"
    return True, f"Событие создано в «{where}»"


# --------------------------------------------------------------------------
# Общее подключение к календарю — им пользуется и чтение (readers.py)
# --------------------------------------------------------------------------

CALENDARS_TTL = 900   # поиск календарей в iCloud — самая долгая операция


def dav_calendars():
    """Подключается к iCloud и возвращает список календарей.

    Само подключение медленное — держим результат в памяти четверть часа.
    Ошибку не глотает: вызывающий решает, что с ней делать.
    """
    saved = cache.get("calendars", CALENDARS_TTL)
    if saved is not None:
        return saved
    import caldav

    client = caldav.DAVClient(url="https://caldav.icloud.com/",
                              username=settings.ICLOUD_USERNAME,
                              password=settings.ICLOUD_APP_PASSWORD)
    # Запрет QUIC — см. пояснение выше, в create_event.
    try:
        import niquests
        client.session.mount("https://", niquests.adapters.HTTPAdapter(disable_http3=True))
    except Exception:
        pass
    return cache.put("calendars", client.principal().calendars())


def humanize_dav(exc: Exception) -> str:
    text = str(exc)
    if "401" in text or "Unauthorized" in text:
        return "Apple не принял пароль приложения — нужен новый"
    return f"не удалось подключиться к iCloud ({type(exc).__name__})"

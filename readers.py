# -*- coding: utf-8 -*-
"""Чтение: события из календаря iCloud и задачи из TickTick.

Нужно, чтобы бот умел не только записывать, но и отвечать на вопросы
«что сегодня», «что по Чио Чио», «когда я свободен».

Как и всё остальное в проекте, функции не бросают исключений наружу:
возвращают {"ok": False, "error": "человеческое объяснение"}.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta

import requests

import cache
import settings
import writers

TIMEOUT = 25
EVENTS_TTL = 120   # события держим в памяти две минуты
TASKS_TTL = 120    # задачи тоже


# --------------------------------------------------------------------------
# Календарь
# --------------------------------------------------------------------------

def _as_local(value):
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=settings.TIMEZONE)
        return value.astimezone(settings.TIMEZONE)
    if isinstance(value, date):
        return datetime.combine(value, time(0, 0), tzinfo=settings.TIMEZONE)
    return None


def _extract(component, window_start, window_end):
    start_prop = component.get("dtstart")
    if start_prop is None:
        return None
    raw_start = start_prop.dt
    all_day = not isinstance(raw_start, datetime)
    start = _as_local(raw_start)

    end_prop = component.get("dtend")
    if end_prop is not None:
        end = _as_local(end_prop.dt)
    else:
        duration = component.get("duration")
        end = (start + duration.dt) if duration is not None else (
            start + (timedelta(days=1) if all_day else timedelta(hours=1)))

    if start is None or end is None or end <= window_start or start >= window_end:
        return None
    if str(component.get("status", "")).upper() == "CANCELLED":
        return None

    return {"title": str(component.get("summary", "") or "Без названия"),
            "start": start, "end": end, "all_day": all_day}


def events(first_day: date, last_day: date) -> dict:
    """События за период включительно."""
    if not settings.ICLOUD_USERNAME or not settings.ICLOUD_APP_PASSWORD:
        return {"ok": False, "error": "не заданы Apple ID или пароль приложения"}

    key = f"events:{first_day}:{last_day}"
    saved = cache.get(key, EVENTS_TTL)
    if saved is not None:
        return saved

    window_start = datetime.combine(first_day, time(0, 0), tzinfo=settings.TIMEZONE)
    window_end = datetime.combine(last_day + timedelta(days=1), time(0, 0), tzinfo=settings.TIMEZONE)

    try:
        calendars = writers.dav_calendars()
    except ImportError:
        return {"ok": False, "error": "не установлена библиотека caldav"}
    except Exception as exc:
        return {"ok": False, "error": writers.humanize_dav(exc)}

    found = []
    for calendar in calendars:
        try:
            try:
                items = calendar.search(start=window_start, end=window_end, event=True, expand=True)
            except Exception:
                items = calendar.search(start=window_start, end=window_end, event=True, expand=False)
            for item in items:
                for component in item.icalendar_instance.walk("VEVENT"):
                    got = _extract(component, window_start, window_end)
                    if got:
                        found.append(got)
        except Exception:
            continue  # один сломанный календарь не должен ронять ответ

    found.sort(key=lambda e: (e["start"], e["title"]))
    return cache.put(key, {"ok": True, "events": found})


def on_day(all_events, day: date):
    return [e for e in all_events
            if e["start"].date() == day
            or (e["all_day"] and e["start"].date() <= day < e["end"].date())]


def free_windows(day_events, day: date):
    """Свободные промежутки внутри рабочего дня длиннее порога."""
    def parse(text, fallback):
        try:
            hour, minute = text.split(":")
            return time(int(hour), int(minute))
        except (ValueError, AttributeError):
            return time(*fallback)

    day_start = datetime.combine(day, parse(settings.DAY_START, (9, 0)), tzinfo=settings.TIMEZONE)
    day_end = datetime.combine(day, parse(settings.DAY_END, (21, 0)), tzinfo=settings.TIMEZONE)

    busy = []
    for event in day_events:
        if event["all_day"]:
            continue
        start, end = max(event["start"], day_start), min(event["end"], day_end)
        if end > start:
            busy.append((start, end))
    busy.sort()

    merged = []
    for start, end in busy:
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])

    windows, cursor = [], day_start
    for start, end in merged:
        if (start - cursor) >= timedelta(minutes=settings.FREE_WINDOW_MIN):
            windows.append((cursor, start))
        cursor = max(cursor, end)
    if (day_end - cursor) >= timedelta(minutes=settings.FREE_WINDOW_MIN):
        windows.append((cursor, day_end))
    return windows


# --------------------------------------------------------------------------
# Задачи
# --------------------------------------------------------------------------

def _parse_moment(raw, tz_name):
    if not raw:
        return None
    text = str(raw).replace("Z", "+00:00")
    if len(text) >= 5 and text[-5] in "+-" and ":" not in text[-5:]:
        text = text[:-2] + ":" + text[-2:]
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=settings.TIMEZONE)
    target = settings.TIMEZONE
    if tz_name:
        try:
            from zoneinfo import ZoneInfo
            target = ZoneInfo(tz_name)
        except Exception:
            target = settings.TIMEZONE
    return moment.astimezone(target)


def tasks() -> dict:
    """Активные задачи. Списки из NEVER_READ не запрашиваются вообще."""
    if not settings.TICKTICK_ACCESS_TOKEN:
        return {"ok": False, "error": "не задан токен TickTick"}

    saved = cache.get("tasks", TASKS_TTL)
    if saved is not None:
        return saved

    session = requests.Session()
    session.headers.update({"Authorization": f"Bearer {settings.TICKTICK_ACCESS_TOKEN}",
                            "Accept": "application/json"})
    try:
        response = session.get(f"{settings.TICKTICK_BASE}/project", timeout=TIMEOUT)
    except requests.RequestException as exc:
        return {"ok": False, "error": f"TickTick не ответил ({type(exc).__name__})"}
    if response.status_code == 401:
        return {"ok": False, "error": "TickTick не принял токен — нужен новый"}
    if response.status_code != 200:
        return {"ok": False, "error": f"TickTick вернул код {response.status_code}"}

    try:
        raw_projects = response.json()
    except ValueError:
        return {"ok": False, "error": "TickTick вернул не-JSON"}

    collected = []
    for project in raw_projects:
        pid, name = project.get("id"), project.get("name", "")
        if not pid or writers.norm(name) in settings.NEVER_READ_KEYS:
            continue
        try:
            data = session.get(f"{settings.TICKTICK_BASE}/project/{pid}/data", timeout=TIMEOUT)
            if data.status_code != 200:
                continue
            payload = data.json()
        except (requests.RequestException, ValueError):
            continue

        columns = {c.get("id"): (c.get("name") or "")
                   for c in (payload.get("columns") or []) if c.get("id")}

        for task in payload.get("tasks") or []:
            if task.get("status") not in (0, None):
                continue
            tz_name = task.get("timeZone")
            collected.append({
                "id": task.get("id", ""),
                "project": name,
                "column": columns.get(task.get("columnId"), ""),
                "sort_order": task.get("sortOrder") or 0,
                "title": (task.get("title") or "").strip() or "Без названия",
                "priority": int(task.get("priority") or 0),
                "due": _parse_moment(task.get("dueDate"), tz_name),
            })

    return cache.put("tasks", {"ok": True, "tasks": collected})


def work_tasks(all_tasks):
    """Только рабочие списки (FOCUS_LISTS)."""
    return [t for t in all_tasks if writers.norm(t.get("project", "")) in settings.FOCUS_KEYS]


def split_by_due(task_list, today: date) -> dict:
    overdue, today_due, later, undated = [], [], [], []
    for task in task_list:
        due = task.get("due")
        if due is None:
            undated.append(task)
        elif due.date() < today:
            overdue.append(task)
        elif due.date() == today:
            today_due.append(task)
        else:
            later.append(task)
    overdue.sort(key=lambda t: t["due"])
    today_due.sort(key=lambda t: -t["priority"])
    later.sort(key=lambda t: t["due"])
    return {"overdue": overdue, "today": today_due, "later": later, "undated": undated}

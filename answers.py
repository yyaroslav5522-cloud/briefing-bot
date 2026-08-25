# -*- coding: utf-8 -*-
"""Ответы на вопросы: «что сегодня», «что по Чио Чио», «когда свободен».

Каждая функция возвращает готовый текст для Telegram. Если источник данных
недоступен, ответ всё равно приходит — с прямой пометкой, чего не хватило.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

import readers
import settings
import writers

WEEKDAYS = ["понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье"]
MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня",
          "июля", "августа", "сентября", "октября", "ноября", "декабря"]
MAX_LINES = 8


def hhmm(moment: datetime) -> str:
    return moment.strftime("%H:%M")


def day_title(day: date, today: date) -> str:
    delta = (day - today).days
    prefix = {0: "Сегодня", 1: "Завтра", 2: "Послезавтра"}.get(delta)
    name = f"{WEEKDAYS[day.weekday()].capitalize()}, {day.day} {MONTHS[day.month - 1]}"
    return f"{prefix} — {name.lower()}" if prefix else name


def short(text: str, limit: int = 42) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def plural(count: int, one: str, few: str, many: str) -> str:
    if 11 <= count % 100 <= 14:
        return many
    if count % 10 == 1:
        return one
    if 2 <= count % 10 <= 4:
        return few
    return many


# --------------------------------------------------------------------------
# «Что у меня сегодня» / «что в четверг»
# --------------------------------------------------------------------------

def day_summary(day: date, today: date) -> str:
    lines = [f"📅 <b>{day_title(day, today)}</b>"]

    calendar = readers.events(day, day)
    if calendar.get("ok"):
        todays = readers.on_day(calendar["events"], day)
        timed = [e for e in todays if not e["all_day"]]
        for event in [e for e in todays if e["all_day"]][:2]:
            lines.append(f"весь день — {short(event['title'])}")
        for event in timed[:6]:
            lines.append(f"{hhmm(event['start'])}–{hhmm(event['end'])} {short(event['title'])}")
        if len(timed) > 6:
            lines.append(f"…и ещё {len(timed) - 6} в календаре")
        if not todays:
            lines.append("Встреч нет.")
        windows = readers.free_windows(todays, day)
        if windows:
            lines.append("Свободно: " + ", ".join(f"{hhmm(a)}–{hhmm(b)}" for a, b in windows[:3]))
    else:
        lines.append(f"⚠️ Календарь недоступен: {calendar.get('error')}")

    found = readers.tasks()
    if found.get("ok"):
        work = readers.work_tasks(found["tasks"])
        buckets = readers.split_by_due(work, day)
        due = buckets["today"]
        lines.append("")
        if due:
            lines.append(f"<b>Задачи на этот день ({len(due)})</b>")
            for task in due[:MAX_LINES]:
                lines.append(f"• {short(task['title'])} — {task['project']}")
            if len(due) > MAX_LINES:
                lines.append(f"…и ещё {len(due) - MAX_LINES}")
        else:
            lines.append("Задач с этим сроком нет.")
        if day == today and buckets["overdue"]:
            count = len(buckets["overdue"])
            oldest = buckets["overdue"][0]
            late = (today - oldest["due"].date()).days
            lines.append(f"Просрочено: {count}. Самая старая — «{short(oldest['title'], 30)}», "
                         f"{late} {plural(late, 'день', 'дня', 'дней')}.")
    else:
        lines.append(f"⚠️ Задачи недоступны: {found.get('error')}")

    return "\n".join(lines)


# --------------------------------------------------------------------------
# «Что по Чио Чио»
# --------------------------------------------------------------------------

def board_summary(query: str, today: date) -> str:
    wanted = writers.norm(query) if query else settings.BOARD_KEY

    found = readers.tasks()
    if not found.get("ok"):
        return f"⚠️ Задачи недоступны: {found.get('error')}"

    mine = [t for t in found["tasks"] if writers.norm(t.get("project", "")) == wanted]
    if not mine:
        names = sorted({t["project"] for t in found["tasks"]})
        return ("Такого списка не нашёл. Вот какие есть:\n"
                + "\n".join(f"• {n}" for n in names[:12]))

    name = mine[0]["project"]
    lines = [f"📋 <b>{name}</b>"]

    in_work = [t for t in mine if writers.norm(t.get("column", "")) == settings.BOARD_COLUMN_KEY]
    in_work.sort(key=lambda t: (t.get("sort_order", 0), t["id"]))

    if in_work:
        lines.append(f"<b>{settings.BOARD_COLUMN} ({len(in_work)})</b>")
        for task in in_work[:MAX_LINES]:
            mark = ""
            if task.get("due"):
                late = (today - task["due"].date()).days
                if late > 0:
                    mark = f" — просрочка {late} {plural(late, 'день', 'дня', 'дней')}"
                elif late == 0:
                    mark = " — срок сегодня"
            lines.append(f"• {short(task['title'])}{mark}")
        if len(in_work) > MAX_LINES:
            lines.append(f"…и ещё {len(in_work) - MAX_LINES} в этой колонке")
    else:
        lines.append(f"В колонке «{settings.BOARD_COLUMN}» пусто.")

    buckets = readers.split_by_due(mine, today)
    lines.append("")
    lines.append(f"Всего в списке: {len(mine)}. Просрочено: {len(buckets['overdue'])}, "
                 f"срок сегодня: {len(buckets['today'])}.")
    return "\n".join(lines)


# --------------------------------------------------------------------------
# «Когда я свободен»
# --------------------------------------------------------------------------

def free_summary(day: date, today: date) -> str:
    calendar = readers.events(day, day)
    if not calendar.get("ok"):
        return f"⚠️ Календарь недоступен: {calendar.get('error')}"

    todays = readers.on_day(calendar["events"], day)
    lines = [f"🕒 <b>{day_title(day, today)}</b>"]

    timed = [e for e in todays if not e["all_day"]]
    if timed:
        lines.append("Занято:")
        for event in timed[:6]:
            lines.append(f"{hhmm(event['start'])}–{hhmm(event['end'])} {short(event['title'])}")
    else:
        lines.append("Встреч нет — день целиком свободен.")

    windows = readers.free_windows(todays, day)
    if windows:
        lines.append("")
        lines.append("<b>Свободные окна</b>")
        for start, end in windows:
            minutes = int((end - start).total_seconds() // 60)
            hours, rest = divmod(minutes, 60)
            length = (f"{hours} ч" if hours else "") + (f" {rest} мин" if rest else "")
            lines.append(f"{hhmm(start)}–{hhmm(end)} ({length.strip()})")
    elif timed:
        lines.append("")
        lines.append(f"Окон длиннее {settings.FREE_WINDOW_MIN} минут нет.")

    return "\n".join(lines)


# --------------------------------------------------------------------------
# «Во сколько встреча с бухгалтером»
# --------------------------------------------------------------------------

def find_event(query: str, today: date, days_ahead: int = 14) -> str:
    stop = {"встреча", "встречу", "событие", "будет", "меня", "моя", "мой"}
    words = [w.strip(".,!?«»\"'") for w in (query or "").lower().split()]
    words = [w for w in words if len(w) > 2 and w not in stop]
    if not words:
        return "Не понял, что искать. Напишите, например: «во сколько встреча с бухгалтером»."

    calendar = readers.events(today, today + timedelta(days=days_ahead))
    if not calendar.get("ok"):
        return f"⚠️ Календарь недоступен: {calendar.get('error')}"

    def matches(title: str) -> bool:
        lowered = title.lower()
        return any(word.rstrip("ыиаеойюя") in lowered for word in words)

    hits = [e for e in calendar["events"] if matches(e["title"])]
    if not hits:
        return (f"За ближайшие {days_ahead} дней ничего похожего на «{short(query, 30)}» "
                "в календаре нет.")

    lines = [f"🔎 Нашёл {len(hits)} {plural(len(hits), 'событие', 'события', 'событий')}:"]
    for event in hits[:6]:
        day = event["start"].date()
        when = day_title(day, today).split(" — ")[0]
        if event["all_day"]:
            lines.append(f"{when}, весь день — {short(event['title'])}")
        else:
            lines.append(f"{when}, {hhmm(event['start'])}–{hhmm(event['end'])} — {short(event['title'])}")
    return "\n".join(lines)


# --------------------------------------------------------------------------
# Точка входа
# --------------------------------------------------------------------------

def answer(parsed: dict, today: date) -> str:
    ask = parsed.get("ask") or "day"
    day = today
    if parsed.get("date"):
        try:
            day = date.fromisoformat(parsed["date"])
        except (TypeError, ValueError):
            day = today

    if ask == "board":
        return board_summary(parsed.get("query") or "", today)
    if ask == "free":
        return free_summary(day, today)
    if ask == "find":
        return find_event(parsed.get("query") or parsed.get("title") or "", today)
    return day_summary(day, today)

# -*- coding: utf-8 -*-
"""Проверка разбора фраз без сети. Нейросеть не дёргается, ничего не создаётся.

Запуск: python3 tools/selftest.py
"""
from __future__ import annotations

import os
import sys
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["LLM_PROVIDER"] = "off"   # проверяем именно запасной разбор

import brain      # noqa: E402
import bot        # noqa: E402
import settings   # noqa: E402
import writers    # noqa: E402

TODAY = date(2026, 8, 24)   # понедельник
failures = []


def expect(condition, what):
    print(("  ok  " if condition else "  FAIL") + f"  {what}")
    if not condition:
        failures.append(what)


def parse(text):
    return brain.understand(text, TODAY)


def main() -> int:
    print("1. Даты")
    expect(parse("завтра купить корм")["date"] == "2026-08-25", "«завтра»")
    expect(parse("послезавтра забрать документы")["date"] == "2026-08-26", "«послезавтра»")
    expect(parse("сегодня оплатить аренду")["date"] == "2026-08-24", "«сегодня»")
    expect(parse("в пятницу приёмка")["date"] == "2026-08-28", "«в пятницу» — ближайшая")
    expect(parse("в понедельник планёрка")["date"] == "2026-08-31", "«в понедельник» — следующий")
    expect(parse("5.09 оплатить счёт")["date"] == "2026-09-05", "дата числом")
    expect(parse("позвонить поставщику")["date"] is None, "без даты — None")

    print("\n2. Время")
    expect(parse("завтра в 15:30 созвон")["time"] == "15:30", "точное время")
    expect(parse("завтра в 3 встреча")["time"] == "15:00", "«в 3» про дела — это 15:00")
    expect(parse("завтра в 9 планёрка")["time"] == "09:00", "«в 9» остаётся утром")
    expect(parse("завтра утром созвон")["time"] == "09:00", "«утром»")
    expect(parse("завтра вечером тренировка")["time"] == "19:00", "«вечером»")

    print("\n3. Событие или задача")
    event = parse("завтра в 15 встреча с бухгалтером на час")
    expect(event["kind"] == "event", "встреча со временем — событие")
    expect(event["duration_min"] == 60, "«на час» — 60 минут")
    expect(parse("оплатить аренду")["kind"] == "task", "дело без времени — задача")
    unclear = parse("встреча с бухгалтером")
    expect(unclear["kind"] == "unclear", "встреча без времени — переспросить")
    expect(bool(unclear["question"]), "вопрос сформулирован")

    print("\n4. Приоритет")
    expect(parse("срочно оплатить аренду")["priority"] == "высокий", "«срочно»")
    expect(parse("купить корм")["priority"] is None, "без слова — None")

    print("\n5. Название чистится от разобранного")
    got = parse("завтра в 15 встреча с бухгалтером на час")["title"]
    expect(got == "Встреча с бухгалтером", f"убраны дата, время, длительность (получили {got!r})")
    got = parse("напомни срочно оплатить аренду до 5.09")["title"]
    expect(got == "Оплатить аренду", f"убраны «напомни», «срочно», дата (получили {got!r})")
    expect(parse("позвонить поставщику")["title"] == "Позвонить поставщику", "обычная фраза цела")

    print("\n6. Сборка момента")
    moment, all_day = brain.to_moment("2026-08-25", "15:30", TODAY)
    expect(moment is not None and moment.hour == 15 and moment.minute == 30, "дата и время собраны")
    expect(all_day is False, "это не «весь день»")
    _, all_day = brain.to_moment("2026-08-25", None, TODAY)
    expect(all_day is True, "без времени — на весь день")
    moment, all_day = brain.to_moment(None, None, TODAY)
    expect(moment is None and all_day is True, "без даты — срока нет")

    print("\n7. Как это выглядит в чате")
    for text in ("завтра в 15 встреча с бухгалтером на час",
                 "срочно оплатить аренду до 5.09",
                 "позвонить поставщику"):
        print(f"     — «{text}»")
        for line in bot.preview(parse(text)).splitlines():
            print(f"       {line}")
    expect("Событие" in bot.preview(parse("завтра в 15 встреча на час")), "событие подписано событием")
    expect("Задача" in bot.preview(parse("купить корм")), "задача подписана задачей")
    expect("без срока" in bot.preview(parse("купить корм")), "отсутствие срока названо прямо")

    print("\n8. ICS для календаря")
    start = datetime(2026, 8, 25, 15, 0, tzinfo=settings.TIMEZONE)
    ics = writers._ics("Встреча с бухгалтером; важно", start, start)
    expect("BEGIN:VEVENT" in ics and "END:VCALENDAR" in ics, "структура на месте")
    expect("\\;" in ics, "точка с запятой экранирована")
    expect("DTSTART;TZID=Europe/Moscow:20260825T150000" in ics, "время с часовым поясом")

    print("\n9. Приоритеты TickTick")
    expect(writers.PRIORITY_BY_NAME["высокий"] == 5, "высокий = 5")
    expect(writers.PRIORITY_BY_NAME["нет"] == 0, "нет = 0")

    print("\n=== Итог ===")
    if failures:
        print(f"Провалено проверок: {len(failures)}")
        for item in failures:
            print(f"  - {item}")
        return 1
    print("Все проверки пройдены.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

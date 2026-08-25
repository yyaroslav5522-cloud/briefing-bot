# -*- coding: utf-8 -*-
"""Проверка разбора фраз без сети. Нейросеть не дёргается, ничего не создаётся.

Запуск: python3 tools/selftest.py
"""
from __future__ import annotations

import os
import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["LLM_PROVIDER"] = "off"   # проверяем именно запасной разбор

import answers    # noqa: E402
import cache      # noqa: E402
import brain      # noqa: E402
import readers    # noqa: E402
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


    print("\n10. Вопрос или поручение")
    expect(parse("что у меня сегодня")["kind"] == "question", "«что у меня сегодня» — вопрос")
    expect(parse("что у меня сегодня")["ask"] == "day", "тип вопроса: день")
    expect(parse("что в четверг")["ask"] == "day", "«что в четверг» — день")
    expect(parse("что в четверг")["date"] == "2026-08-27", "четверг вычислен верно")
    q = parse("что по Чио Чио")
    expect(q["kind"] == "question" and q["ask"] == "board", "«что по Чио Чио» — доска")
    expect("чио" in (q.get("query") or "").lower(), f"название списка вытащено ({q.get('query')!r})")
    expect(parse("когда я свободен завтра")["ask"] == "free", "«когда свободен» — окна")
    f = parse("во сколько встреча с бухгалтером")
    expect(f["ask"] == "find", "«во сколько ...» — поиск")
    expect("бухгалтер" in (f.get("query") or ""), f"что искать вытащено ({f.get('query')!r})")
    expect(parse("завтра в 15 встреча с бухгалтером")["kind"] == "event", "поручение осталось поручением")
    expect(parse("купить корм")["kind"] == "task", "простая задача не стала вопросом")

    print("\n11. Ответы на вопросы (данные подставные, сеть не нужна)")

    def dt(day, hour, minute=0):
        return datetime.combine(day, time(hour, minute), tzinfo=settings.TIMEZONE)

    readers.events = lambda a, b: {"ok": True, "events": [
        {"title": "Планёрка управляющих", "start": dt(TODAY, 9, 30), "end": dt(TODAY, 11, 0), "all_day": False},
        {"title": "Приёмка на Ленина", "start": dt(TODAY, 15, 0), "end": dt(TODAY, 16, 0), "all_day": False},
        {"title": "Встреча с бухгалтером", "start": dt(TODAY + timedelta(days=3), 15, 0),
         "end": dt(TODAY + timedelta(days=3), 16, 0), "all_day": False},
    ]}
    readers.tasks = lambda: {"ok": True, "tasks": [
        {"id": "a", "project": "Чио Чио", "column": "В работе", "sort_order": 10,
         "title": "Согласовать вывеску", "priority": 3, "due": dt(TODAY, 12)},
        {"id": "b", "project": "Чио Чио", "column": "В работе", "sort_order": 20,
         "title": "Нанять управляющего", "priority": 0, "due": None},
        {"id": "c", "project": "Чио Чио", "column": "Бэклог", "sort_order": 30,
         "title": "Открыть 5-ю точку", "priority": 5, "due": dt(TODAY - timedelta(days=100), 12)},
        {"id": "d", "project": "Личное", "column": "", "sort_order": 0,
         "title": "Оплатить аренду", "priority": 5, "due": dt(TODAY, 12)},
        {"id": "e", "project": "Саморазвитие", "column": "", "sort_order": 0,
         "title": "Прочитать книгу", "priority": 5, "due": dt(TODAY, 12)},
    ]}

    day_text = answers.answer(parse("что у меня сегодня"), TODAY)
    print("- " * 28); print(day_text); print("- " * 28)
    expect("09:30" in day_text, "встречи с временами")
    expect("Свободно:" in day_text, "свободные окна показаны")
    expect("Оплатить аренду" in day_text, "задача на сегодня в ответе")
    expect("Прочитать книгу" not in day_text, "список вне рабочих не попал в ответ")
    expect("Просрочено: 1" in day_text, "просрочка посчитана")

    board_text = answers.answer(parse("что по Чио Чио"), TODAY)
    print("- " * 28); print(board_text); print("- " * 28)
    expect("В работе (2)" in board_text, "колонка «В работе» и её размер")
    expect(board_text.index("Согласовать вывеску") < board_text.index("Нанять управляющего"),
           "порядок как на доске")
    expect("Открыть 5-ю точку" not in board_text.split("Всего")[0], "бэклог не лезет в ответ")
    expect("Всего в списке: 3" in board_text, "итог по списку")

    free_text = answers.answer(parse("когда я свободен сегодня"), TODAY)
    print("- " * 28); print(free_text); print("- " * 28)
    expect("11:00" in free_text and "15:00" in free_text, "окно между встречами")
    expect("4 ч" in free_text, "длительность окна словами")

    find_text = answers.answer(parse("во сколько встреча с бухгалтером"), TODAY)
    print("- " * 28); print(find_text); print("- " * 28)
    expect("15:00" in find_text, "время найденного события")
    expect("етверг" in find_text, "день недели назван")

    print("\n12. Источник недоступен — ответ всё равно приходит")
    readers.events = lambda a, b: {"ok": False, "error": "Apple не принял пароль приложения"}
    broken = answers.answer(parse("что у меня сегодня"), TODAY)
    expect("Календарь недоступен" in broken, "поломка календаря названа прямо")
    expect("Оплатить аренду" in broken, "задачи при этом показаны")


    print("\n13. Память на несколько минут")
    cache.clear()
    calls = {"n": 0}

    def counted():
        calls["n"] += 1
        saved = cache.get("проба", 60)
        if saved is not None:
            return saved
        return cache.put("проба", {"ok": True, "value": calls["n"]})

    first, second = counted(), counted()
    expect(first == second, "второй вызов вернул то же самое")
    expect(second["value"] == 1, "повторного похода в сеть не было")
    cache.clear()
    third = counted()
    expect(third["value"] == 3, "после сброса данные берутся заново")
    expect(cache.get("проба", 0) is None, "нулевой срок жизни означает «протухло»")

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

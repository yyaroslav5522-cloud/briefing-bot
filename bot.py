# -*- coding: utf-8 -*-
"""Телеграм-бот: сказал фразу — он показал, что понял, вы подтвердили.

Запуск:  python3 bot.py
Логи:    journalctl -u briefing-bot -f

Ничего не создаёт без вашего подтверждения. Любая ошибка объясняется в чат,
а не прячется в лог.
"""
from __future__ import annotations

import json
import logging
import time
from datetime import datetime

import requests

import answers
import brain
import settings
import writers

log = logging.getLogger("bot")

API = f"https://api.telegram.org/bot{settings.TELEGRAM_BOT_TOKEN}"
MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня",
          "июля", "августа", "сентября", "октября", "ноября", "декабря"]

HELP = (
    "Пишите или диктуйте обычной фразой — я разберу и покажу, что понял.\n\n"
    "<b>Примеры</b>\n"
    "• завтра в 15 встреча с бухгалтером на час\n"
    "• в пятницу приёмка на Ленина в 11\n"
    "• напомни оплатить аренду до 5 числа, срочно\n"
    "• задача в Чио Чио: согласовать вывеску\n\n"
    "<b>А ещё можно спрашивать</b>\n"
    "• что у меня сегодня\n"
    "• что в четверг\n"
    "• что по Чио Чио\n"
    "• когда я свободен завтра\n"
    "• во сколько встреча с бухгалтером\n\n"
    "Чтобы надиктовать — нажмите микрофон на клавиатуре телефона, "
    "а не кнопку голосового сообщения. Текст будет виден до отправки.\n\n"
    "Если я понял неправильно — просто напишите поправку, "
    "нажимать «Отмена» не обязательно."
)


def load_state() -> dict:
    try:
        return json.loads(settings.STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"offset": 0, "pending": {}}


def save_state(state: dict) -> None:
    try:
        settings.STATE_FILE.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    except OSError as exc:
        log.warning("не удалось сохранить состояние: %s", exc)


def api(method: str, payload: dict, timeout: int = 40):
    try:
        response = requests.post(f"{API}/{method}", json=payload, timeout=timeout)
        return response.json()
    except requests.RequestException as exc:
        log.warning("%s не прошёл: %s", method, exc)
        return {"ok": False}


def send(chat_id, text: str, buttons=None) -> None:
    payload = {"chat_id": chat_id, "text": text, "parse_mode": "HTML",
               "disable_web_page_preview": True}
    if buttons:
        payload["reply_markup"] = {"inline_keyboard": buttons}
    api("sendMessage", payload)


def edit(chat_id, message_id, text: str) -> None:
    api("editMessageText", {"chat_id": chat_id, "message_id": message_id,
                            "text": text, "parse_mode": "HTML"})


def human_date(iso) -> str:
    if not iso:
        return "без срока"
    try:
        day = datetime.fromisoformat(iso).date()
    except ValueError:
        return str(iso)
    today = datetime.now(settings.TIMEZONE).date()
    delta = (day - today).days
    prefix = {0: "сегодня, ", 1: "завтра, ", 2: "послезавтра, "}.get(delta, "")
    return f"{prefix}{day.day} {MONTHS[day.month - 1]}"


def preview(parsed: dict) -> str:
    kind = parsed.get("kind")
    title = (parsed.get("title") or "").strip()

    if kind == "event":
        lines = ["📅 <b>Событие в календарь</b>", f"<b>{title}</b>",
                 f"Когда: {human_date(parsed.get('date'))}, {parsed.get('time') or '—'}"]
        minutes = parsed.get("duration_min") or settings.DEFAULT_EVENT_MINUTES
        lines.append(f"Длительность: {minutes} мин"
                     + ("" if parsed.get("duration_min") else " (по умолчанию)"))
    else:
        lines = ["✅ <b>Задача в TickTick</b>", f"<b>{title}</b>",
                 f"Список: {parsed.get('list') or settings.DEFAULT_LIST}"]
        when = human_date(parsed.get("date"))
        if parsed.get("time"):
            when += f", {parsed['time']}"
        lines.append(f"Срок: {when}")
        if parsed.get("priority") and parsed["priority"] != "нет":
            lines.append(f"Приоритет: {parsed['priority']}")

    source = parsed.get("source", "")
    if source.startswith("правила"):
        lines.append(f"\n<i>Разобрано без нейросети: {source}</i>")
    return "\n".join(lines)


BUTTONS = [[{"text": "✅ Создать", "callback_data": "go"},
            {"text": "✖️ Отмена", "callback_data": "no"}]]


def allowed(chat_id) -> bool:
    if not settings.ALLOWED_CHAT_ID:
        return True
    return str(chat_id) == str(settings.ALLOWED_CHAT_ID)


def handle_text(state: dict, chat_id, text: str) -> None:
    text = text.strip()
    if text in ("/start", "/help"):
        send(chat_id, HELP)
        return
    if text.lower() in ("отмена", "/отмена"):
        state["pending"].pop(str(chat_id), None)
        send(chat_id, "Отменил.")
        return

    today = datetime.now(settings.TIMEZONE).date()
    previous = state["pending"].get(str(chat_id))
    lists = list(writers.list_projects().keys())

    parsed = brain.understand(text, today, lists=lists, previous=previous)

    # Вопрос — отвечаем сразу, ничего не создаём и подтверждения не просим.
    if parsed.get("kind") == "question":
        state["pending"].pop(str(chat_id), None)
        api("sendChatAction", {"chat_id": chat_id, "action": "typing"}, timeout=15)
        try:
            send(chat_id, answers.answer(parsed, today))
        except Exception:
            log.exception("не смог собрать ответ на вопрос")
            send(chat_id, "⚠️ Не смог собрать ответ. Попробуйте переспросить.")
        return

    if parsed.get("kind") == "unclear":
        state["pending"][str(chat_id)] = parsed
        question = parsed.get("question") or "Не понял. Уточните, пожалуйста."
        send(chat_id, f"🤔 {question}")
        return

    state["pending"][str(chat_id)] = parsed
    send(chat_id, preview(parsed), BUTTONS)


def do_create(parsed: dict):
    today = datetime.now(settings.TIMEZONE).date()
    moment, all_day = brain.to_moment(parsed.get("date"), parsed.get("time"), today)
    title = (parsed.get("title") or "").strip() or "Без названия"

    if parsed.get("kind") == "event":
        if moment is None or all_day:
            return False, "для события нужны дата и время"
        return writers.create_event(title, moment, parsed.get("duration_min") or 0)

    priority = writers.PRIORITY_BY_NAME.get(str(parsed.get("priority") or "нет"), 0)
    return writers.create_task(title, parsed.get("list") or settings.DEFAULT_LIST,
                               due=moment, all_day=all_day, priority=priority)


def handle_callback(state: dict, query: dict) -> None:
    message = query.get("message") or {}
    chat_id = (message.get("chat") or {}).get("id")
    message_id = message.get("message_id")
    api("answerCallbackQuery", {"callback_query_id": query.get("id")}, timeout=15)

    parsed = state["pending"].get(str(chat_id))
    if not parsed:
        edit(chat_id, message_id, "Это предложение уже неактуально.")
        return

    if query.get("data") == "no":
        state["pending"].pop(str(chat_id), None)
        edit(chat_id, message_id, "Отменил, ничего не создал.")
        return

    ok, note = do_create(parsed)
    state["pending"].pop(str(chat_id), None)
    mark = "✅" if ok else "⚠️"
    edit(chat_id, message_id, f"{preview(parsed)}\n\n{mark} {note}")


def handle_voice(chat_id) -> None:
    if not settings.VOICE_ENABLED:
        send(chat_id, "Голосовые я пока не расшифровываю.\n\n"
                      "Надиктуйте текстом: нажмите <b>микрофон на клавиатуре</b> "
                      "телефона в поле ввода — айфон превратит речь в текст, "
                      "и вы увидите его до отправки.")
        return
    send(chat_id, "Распознавание голосовых включено, но ещё не реализовано.")


def main() -> None:
    logging.basicConfig(level=getattr(logging, settings.LOG_LEVEL, logging.INFO),
                        format="%(asctime)s %(levelname)s %(message)s")
    if not settings.TELEGRAM_BOT_TOKEN:
        log.error("нет TELEGRAM_BOT_TOKEN — бот не запустится")
        return

    me = api("getMe", {}, timeout=20)
    if not me.get("ok"):
        log.error("Telegram не принял токен бота: %s", me)
        return
    log.info("бот @%s запущен, нейросеть: %s",
             me["result"].get("username"), settings.LLM_PROVIDER)

    state = load_state()

    while True:
        payload = {"timeout": settings.POLL_TIMEOUT, "offset": state.get("offset", 0),
                   "allowed_updates": ["message", "callback_query"]}
        data = api("getUpdates", payload, timeout=settings.POLL_TIMEOUT + 15)
        if not data.get("ok"):
            time.sleep(5)
            continue

        for update in data.get("result", []):
            state["offset"] = update["update_id"] + 1
            chat_id = None
            try:
                if "callback_query" in update:
                    query = update["callback_query"]
                    chat_id = ((query.get("message") or {}).get("chat") or {}).get("id")
                    if allowed(chat_id):
                        handle_callback(state, query)
                    continue

                message = update.get("message") or {}
                chat_id = (message.get("chat") or {}).get("id")
                if not allowed(chat_id):
                    log.info("сообщение от чужого чата %s — пропущено", chat_id)
                    continue
                if "voice" in message or "audio" in message:
                    handle_voice(chat_id)
                elif message.get("text"):
                    handle_text(state, chat_id, message["text"])
            except Exception:
                log.exception("сбой при обработке обновления")
                if chat_id:
                    try:
                        send(chat_id, "⚠️ Что-то сломалось у меня внутри. "
                                      "Сообщение не потерялось — повторите, пожалуйста.")
                    except Exception:
                        pass
            finally:
                save_state(state)


if __name__ == "__main__":
    main()

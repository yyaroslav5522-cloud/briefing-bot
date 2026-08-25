# -*- coding: utf-8 -*-
"""Крошечная память на несколько минут.

Бот отвечает на вопросы, опрашивая TickTick и календарь. Данные там меняются
не каждую секунду, а сетевые запросы медленные — поэтому ответы держим
недолго в памяти. После создания задачи или встречи память сбрасывается,
чтобы вы сразу увидели то, что только что завели.
"""
from __future__ import annotations

import time

_store: dict = {}


def get(key: str, ttl_seconds: int):
    """Возвращает сохранённое значение или None, если протухло."""
    found = _store.get(key)
    if found and (time.time() - found[0]) < ttl_seconds:
        return found[1]
    return None


def put(key: str, value):
    _store[key] = (time.time(), value)
    return value


def clear() -> None:
    _store.clear()

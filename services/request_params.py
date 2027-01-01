"""Безопасное чтение параметров запроса: JSON-тело и числовые аргументы.

``request.get_json(silent=True) or {}`` возвращает не только словарь: для
тела ``[1, 2]``, ``"str"``, ``123`` или ``null`` это список/строка/число,
и следующий же ``data.get(...)`` роняет обработчик в 500. Аналогично
``request.args.get('page', type=int)`` принимает любое число из URL, а
SQLite не умеет биндить целые больше 64 бит — ``OverflowError`` и 500.
Хелперы ниже отсекают такие значения до запроса в БД.
"""
from flask import request

# SQLite INTEGER — знаковое 64-битное; всё больше него не биндится и
# роняет запрос исключением OverflowError.
SQLITE_INT_MAX = 2 ** 63 - 1


def json_object():
    """JSON-тело запроса как dict; всё остальное — пустой словарь."""
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


def payload_object():
    """JSON (dict) или form-данные как dict — для смешанных эндпоинтов."""
    data = request.get_json(silent=True)
    if isinstance(data, dict):
        return data
    return request.form


def text_field(data, key, default=''):
    """Строковое поле из тела: не-строки приводятся к строке, None → default."""
    value = data.get(key) if data is not None else None
    if value is None:
        return default
    if isinstance(value, str):
        return value
    return str(value)


def int_arg(name, default=None, *, minimum=None, maximum=SQLITE_INT_MAX):
    """Целочисленный query-параметр в допустимых для SQLite пределах.

    Нечисловое, слишком большое (|value| > 2**63-1) или выходящее за
    ``minimum``/``maximum`` значение заменяется на ``default`` (обычно
    None/1), чтобы обработчик не дошёл до БД с невыполнимым запросом.
    """
    raw = request.args.get(name)
    if raw is None:
        return default
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return default
    if abs(value) > SQLITE_INT_MAX:
        return default
    if minimum is not None and value < minimum:
        return default
    if maximum is not None and value > maximum:
        return default
    return value

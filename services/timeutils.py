"""Единый источник текущего времени в UTC.

``datetime.utcnow()`` помечен устаревшим (DeprecationWarning в Python
3.12+) и возвращает «наивный» datetime без зоны — при сравнениях легко
перепутать его с локальным временем. Все модели приложения хранят время
в UTC без зоны (SQLite не поддерживает tz-aware значения единообразно),
поэтому:

- ``utcnow()`` — текущее UTC-время без зоны: замена ``datetime.utcnow()``
  для default-значений колонок и бизнес-логики;
- ``to_storage(value)`` — приводит произвольный datetime к UTC без зоны
  (нужно при разборе ISO-строк с суффиксом ``Z``/смещением из бэкапов);
- ``iso_utc(value)`` — сериализует значение (наивное = UTC) в ISO-строку
  с явным ``+00:00``: клиентский JS и внешние бэкапы больше не угадывают
  зону по «голой» дате.
"""
from datetime import datetime, timezone


def utcnow():
    """Текущее UTC-время как «наивный» datetime (как раньше, без warning)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def to_storage(value):
    """Приводит datetime к UTC без зоны; None и мусор пробрасываются как есть."""
    if not isinstance(value, datetime):
        return value
    if value.tzinfo is not None:
        value = value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


def iso_utc(value):
    """ISO-строка с явной зоной UTC; для наивных datetime зона = UTC."""
    if not value:
        return ''
    if not isinstance(value, datetime):
        return ''
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    else:
        value = value.astimezone(timezone.utc)
    return value.isoformat()

"""Безопасная классификация ошибок блокировок SQLite без SQL и данных."""
import sqlite3


def lock_kind(error):
    """Вернуть busy/locked только для известных SQLite-кодов, иначе None.

    Расширенные коды SQLite хранят базовый код в младшем байте.
    Не анализируем текст ошибки: он может содержать пользовательские данные.
    """
    if not isinstance(error, sqlite3.Error):
        return None
    code = getattr(error, 'sqlite_errorcode', None)
    if not isinstance(code, int):
        return None
    return {sqlite3.SQLITE_BUSY: 'busy', sqlite3.SQLITE_LOCKED: 'locked'}.get(code & 0xff)

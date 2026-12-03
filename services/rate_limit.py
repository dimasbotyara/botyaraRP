"""Простой in-memory ограничитель частоты (аудит п. 31).

Рассчитан на один процесс приложения (как и очередь генерации).
Скользящее окно: храним отметки времени неудачных попыток для ключа.
"""
import threading
import time
from collections import defaultdict, deque


class RateLimiter:
    def __init__(self):
        self._lock = threading.Lock()
        self._hits = defaultdict(deque)

    def _prune(self, key, window, now):
        hits = self._hits.get(key)
        if not hits:
            return
        while hits and now - hits[0] > window:
            hits.popleft()
        if not hits:
            self._hits.pop(key, None)

    def is_limited(self, key, limit, window):
        """True, если лимит попыток за окно уже исчерпан."""
        now = time.monotonic()
        with self._lock:
            self._prune(key, window, now)
            hits = self._hits.get(key)
            return bool(hits) and len(hits) >= limit

    def retry_after(self, key, window):
        """Секунд до освобождения самой старой попытки."""
        now = time.monotonic()
        with self._lock:
            hits = self._hits.get(key)
            if not hits:
                return 0
            return max(1, int(window - (now - hits[0])) + 1)

    def hit(self, key, window):
        now = time.monotonic()
        with self._lock:
            self._prune(key, window, now)
            self._hits[key].append(now)

    def reset(self, key):
        with self._lock:
            self._hits.pop(key, None)


login_limiter = RateLimiter()

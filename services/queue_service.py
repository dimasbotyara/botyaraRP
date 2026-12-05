import logging
import os
import sqlite3
import threading
import time
from collections import OrderedDict
from contextlib import contextmanager

from services.sqlite_diagnostics import lock_kind

logger = logging.getLogger(__name__)


class GenerationQueue:
    """
    Глобальная очередь генерации.
    Гарантирует что одновременно идёт только одна генерация.

    In-memory вариант: используется в тестах и как запасной, когда
    база не SQLite. Для приложения create_app подключает
    SqliteGenerationQueue — общую для нескольких процессов (аудит п. 21).
    Все операции над состоянием выполняются под общим lock.
    """
    def __init__(self):
        self._lock = threading.Lock()
        self._current_task = None  # ID текущей задачи (user_id, chat_id)
        self._queue = OrderedDict()  # task_id -> event
        self._cancel_flags = {}  # task_id -> threading.Event

    def get_position(self, task_id):
        """Получить позицию в очереди. 0 = сейчас генерируется, -1 = не в очереди"""
        with self._lock:
            if self._current_task == task_id:
                return 0
            keys = list(self._queue.keys())
            if task_id in keys:
                return keys.index(task_id) + 1
            return -1

    def enqueue(self, task_id):
        """
        Добавить задачу в очередь. Возвращает (event, cancel_flag).
        event.wait() блокирует до тех пор, пока не наступит очередь.
        """
        ready_event = threading.Event()
        cancel_flag = threading.Event()

        with self._lock:
            self._cancel_flags[task_id] = cancel_flag
            if self._current_task is None:
                self._current_task = task_id
                ready_event.set()  # Сразу готов
            else:
                self._queue[task_id] = ready_event

        return ready_event, cancel_flag

    def dequeue(self, task_id):
        """Задача завершена, освободить очередь для следующей."""
        with self._lock:
            if self._current_task == task_id:
                self._current_task = None
                # Запускаем следующую задачу если есть
                if self._queue:
                    next_task_id, next_event = self._queue.popitem(last=False)
                    self._current_task = next_task_id
                    next_event.set()

            elif task_id in self._queue:
                del self._queue[task_id]

            if task_id in self._cancel_flags:
                del self._cancel_flags[task_id]

    def cancel(self, task_id):
        """Отменить конкретную генерацию."""
        with self._lock:
            flag = self._cancel_flags.get(task_id)
            if flag:
                flag.set()
                return True
            return False

    def cancel_by_prefix(self, prefix):
        """Отменить все задачи чата одним атомарным действием."""
        with self._lock:
            flags = [flag for task_id, flag in self._cancel_flags.items()
                     if task_id.startswith(prefix)]
            for flag in flags:
                flag.set()
            return len(flags)

    def is_cancelled(self, task_id):
        with self._lock:
            flag = self._cancel_flags.get(task_id)
            return flag.is_set() if flag else False

    def queue_size(self):
        with self._lock:
            return len(self._queue)

    def snapshot(self):
        """Моментальный снимок очереди, без идентификаторов задач."""
        with self._lock:
            return {'running': int(self._current_task is not None), 'queued': len(self._queue)}


class SqliteGenerationQueue:
    """Очередь генерации, общая для нескольких процессов (аудит п. 21).

    Состояние хранится в отдельном SQLite-файле (не в основной базе —
    очередь эфемерна и не должна попадать в бэкапы). Записи меняются
    короткими транзакциями BEGIN IMMEDIATE, поэтому взаимное исключение
    и отмена работают между любыми процессами на этой машине.

    Интерфейс совпадает с GenerationQueue: enqueue возвращает
    (ready_event, cancel_flag), которые выставляет фоновый poller.
    Зависшие задачи умершего процесса убираются по протухшему heartbeat.
    """

    POLL_INTERVAL = 0.25
    STALE_AFTER = 10.0
    LOCK_WAIT_LOG_SECONDS = 0.1

    def __init__(self, db_path):
        self.db_path = db_path
        os.makedirs(os.path.dirname(db_path) or '.', exist_ok=True)
        self._pollers = {}  # task_id -> stop event
        self._pollers_lock = threading.Lock()
        with self._connect() as conn:
            conn.execute('PRAGMA journal_mode=WAL')
            conn.execute('''
                CREATE TABLE IF NOT EXISTS generation_queue (
                    task_id TEXT PRIMARY KEY,
                    status TEXT NOT NULL DEFAULT 'queued',
                    cancel_requested INTEGER NOT NULL DEFAULT 0,
                    created_at REAL NOT NULL,
                    heartbeat REAL NOT NULL
                )
            ''')

    @contextmanager
    def _connect(self):
        # Контекст sqlite3 сам по себе не закрывает соединение —
        # закрываем явно, коммитим/откатываем транзакцию.
        conn = sqlite3.connect(self.db_path, timeout=15)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception as exc:
            kind = lock_kind(exc)
            if kind:
                logger.warning('sqlite_lock_failure database=queue kind=%s', kind)
            conn.rollback()
            raise
        finally:
            conn.close()

    def _begin_immediate(self, conn):
        # Это время захвата write-lock очереди, не время всей транзакции.
        start = time.monotonic()
        try:
            conn.execute('BEGIN IMMEDIATE')
        finally:
            elapsed = time.monotonic() - start
            if elapsed >= self.LOCK_WAIT_LOG_SECONDS:
                logger.warning('sqlite_lock_wait database=queue wait_ms=%d', round(elapsed * 1000))

    def _promote(self, conn):
        """Продвигает следующую задачу, если нет живого исполнителя.
        Вызывается внутри транзакции BEGIN IMMEDIATE."""
        now = time.time()
        running = conn.execute(
            "SELECT task_id, heartbeat FROM generation_queue WHERE status='running'").fetchone()
        if running:
            if now - running['heartbeat'] <= self.STALE_AFTER:
                return None
            # Исполнитель умер — убираем зависшую задачу
            conn.execute('DELETE FROM generation_queue WHERE task_id=?', (running['task_id'],))
            logger.warning('queue_stale_lease_removed reason=heartbeat_expired')
        next_task = conn.execute(
            "SELECT task_id FROM generation_queue WHERE status='queued' "
            "ORDER BY created_at, task_id LIMIT 1").fetchone()
        if next_task:
            conn.execute(
                "UPDATE generation_queue SET status='running', heartbeat=? WHERE task_id=?",
                (now, next_task['task_id']))
            return next_task['task_id']
        return None

    def enqueue(self, task_id):
        ready_event = threading.Event()
        cancel_flag = threading.Event()
        stop = threading.Event()

        with self._connect() as conn:
            self._begin_immediate(conn)
            now = time.time()
            conn.execute(
                'INSERT OR REPLACE INTO generation_queue (task_id, status, cancel_requested, created_at, heartbeat) '
                "VALUES (?, 'queued', 0, ?, ?)", (task_id, now, now))
            promoted = self._promote(conn)
        if promoted == task_id:
            ready_event.set()

        with self._pollers_lock:
            self._pollers[task_id] = stop

        def poll():
            while not stop.wait(self.POLL_INTERVAL):
                if stop.is_set():
                    return
                try:
                    with self._connect() as conn:
                        self._begin_immediate(conn)
                        row = conn.execute(
                            'SELECT status, cancel_requested FROM generation_queue WHERE task_id=?',
                            (task_id,)).fetchone()
                        if row is None:
                            return
                        if row['cancel_requested']:
                            cancel_flag.set()
                        if row['status'] == 'running':
                            ready_event.set()
                            conn.execute(
                                'UPDATE generation_queue SET heartbeat=? WHERE task_id=?',
                                (time.time(), task_id))
                        else:
                            # На случай смерти исполнителя продвигаем очередь сами
                            self._promote(conn)
                except sqlite3.Error as exc:
                    if stop.is_set():
                        return
                    logger.error('queue_poll_failed error_type=%s', type(exc).__name__)

        threading.Thread(target=poll, daemon=True, name=f'queue-poll-{task_id[:16]}').start()
        return ready_event, cancel_flag

    def dequeue(self, task_id):
        with self._pollers_lock:
            stop = self._pollers.pop(task_id, None)
        if stop:
            stop.set()
        with self._connect() as conn:
            self._begin_immediate(conn)
            conn.execute('DELETE FROM generation_queue WHERE task_id=?', (task_id,))
            self._promote(conn)

    def get_position(self, task_id):
        with self._connect() as conn:
            row = conn.execute(
                'SELECT status, created_at FROM generation_queue WHERE task_id=?',
                (task_id,)).fetchone()
            if row is None:
                return -1
            if row['status'] == 'running':
                return 0
            ahead = conn.execute(
                "SELECT COUNT(*) FROM generation_queue WHERE status='queued' "
                'AND (created_at < ? OR (created_at = ? AND task_id < ?))',
                (row['created_at'], row['created_at'], task_id)).fetchone()[0]
            return ahead + 1

    def cancel(self, task_id):
        with self._connect() as conn:
            cursor = conn.execute(
                'UPDATE generation_queue SET cancel_requested=1 WHERE task_id=?', (task_id,))
            return cursor.rowcount > 0

    def cancel_by_prefix(self, prefix):
        # substr вместо LIKE: '_' в префиксе не должен быть джокером
        with self._connect() as conn:
            cursor = conn.execute(
                'UPDATE generation_queue SET cancel_requested=1 WHERE substr(task_id, 1, ?) = ?',
                (len(prefix), prefix))
            return cursor.rowcount

    def is_cancelled(self, task_id):
        with self._connect() as conn:
            row = conn.execute(
                'SELECT cancel_requested FROM generation_queue WHERE task_id=?',
                (task_id,)).fetchone()
            return bool(row and row['cancel_requested'])

    def queue_size(self):
        with self._connect() as conn:
            return conn.execute(
                "SELECT COUNT(*) FROM generation_queue WHERE status='queued'").fetchone()[0]

    def snapshot(self):
        """Один SQL-снимок; running — занятые lease, не процессы модели."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT COALESCE(SUM(status='running'), 0), "
                "COALESCE(SUM(status='queued'), 0) FROM generation_queue").fetchone()
            return {'running': row[0], 'queued': row[1]}


class _QueueProxy:
    """Глобальная точка доступа: бэкенд выбирается при создании приложения.

    По умолчанию — память (тесты, запасной вариант); create_app
    переключает на SQLite-очередь для общей работы нескольких процессов.
    """

    def __init__(self):
        self._backend = GenerationQueue()

    def configure(self, backend):
        self._backend = backend

    def __getattr__(self, name):
        return getattr(self._backend, name)


# Глобальный экземпляр
generation_queue = _QueueProxy()

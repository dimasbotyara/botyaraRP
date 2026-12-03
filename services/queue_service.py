import threading
from collections import OrderedDict


class GenerationQueue:
    """
    Глобальная очередь генерации.
    Гарантирует что одновременно идёт только одна генерация.

    ВАЖНО (аудит п. 21): очередь живёт в памяти процесса. Приложение
    должно запускаться ОДНИМ процессом (serve.py/waitress, пул потоков);
    несколько воркеров/процессов сломают общие параллелизм и отмену.
    Для масштабирования нужна внешняя очередь (Redis/RQ и т.п.).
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


# Глобальный экземпляр
generation_queue = GenerationQueue()

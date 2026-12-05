"""Фоновые задачи внутри процесса (аудит п. 50).

Долгие операции (vision-описание внешности) выполняются в отдельном
потоке, а запрос возвращает job_id сразу. Клиент опрашивает статус и
может отменить задачу. Как и очередь генерации, реестр живёт в памяти
одного процесса приложения.
"""
import threading
import time
import uuid


class JobCancelled(Exception):
    """Задача отменена пользователем."""


class Job:
    def __init__(self, kind, user_id, meta=None):
        self.id = uuid.uuid4().hex
        self.kind = kind
        self.user_id = user_id
        self.meta = meta or {}
        self.status = 'running'
        self.result = None
        self.error = None
        self.cancel_flag = threading.Event()
        self.started_at = time.monotonic()
        self.finished_at = None

    def snapshot(self):
        return {
            'id': self.id,
            'kind': self.kind,
            'status': self.status,
            'result': self.result,
            'error': self.error,
            'elapsed': round((self.finished_at or time.monotonic()) - self.started_at, 1),
            **self.meta,
        }


class JobRunner:
    """Реестр фоновых задач с отменой и автоочисткой завершённых."""

    FINISHED_TTL = 600  # секунд храним завершённые задачи для опроса

    def __init__(self):
        self._lock = threading.Lock()
        self._jobs = {}

    def _cleanup(self):
        now = time.monotonic()
        stale = [jid for jid, j in self._jobs.items()
                 if j.finished_at and now - j.finished_at > self.FINISHED_TTL]
        for jid in stale:
            self._jobs.pop(jid, None)

    def find_running(self, kind, user_id, **meta):
        """Уже запущенная задача того же типа/пользователя/цели."""
        with self._lock:
            for job in self._jobs.values():
                if (job.status == 'running' and job.kind == kind
                        and job.user_id == user_id
                        and all(job.meta.get(k) == v for k, v in meta.items())):
                    return job
        return None

    def start(self, kind, user_id, fn, meta=None):
        """Запускает fn(cancel_flag=...) в фоне; возвращает Job."""
        job = Job(kind, user_id, meta)
        with self._lock:
            self._cleanup()
            self._jobs[job.id] = job

        def run():
            try:
                job.result = fn(cancel_flag=job.cancel_flag)
                job.status = 'cancelled' if job.cancel_flag.is_set() else 'done'
            except JobCancelled:
                job.status = 'cancelled'
            except Exception as e:
                job.status = 'error'
                job.error = str(e)
            finally:
                job.finished_at = time.monotonic()

        threading.Thread(target=run, daemon=True, name=f'job-{kind}-{job.id[:8]}').start()
        return job

    def get(self, job_id):
        with self._lock:
            return self._jobs.get(job_id)

    def cancel(self, job_id):
        with self._lock:
            job = self._jobs.get(job_id)
            if job and job.status == 'running':
                job.cancel_flag.set()
                return True
        return False

    def cancel_user_jobs(self, user_id):
        """Отменяет все запущенные задачи пользователя (например, перед удалением аккаунта)."""
        cancelled = 0
        with self._lock:
            for job in self._jobs.values():
                if job.status == 'running' and job.user_id == user_id:
                    job.cancel_flag.set()
                    cancelled += 1
        return cancelled


# Глобальный экземпляр (один процесс приложения)
job_runner = JobRunner()

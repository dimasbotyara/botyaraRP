"""Изолированный синтетический тест SQLite-очереди без доступа к данным сайта.

Запуск: python -m tools.queue_load --clients 8 --jobs 32 --work-ms 50
"""
import argparse
import json
import logging
import math
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from services.queue_service import SqliteGenerationQueue


class LockCounter(logging.Handler):
    def __init__(self):
        super().__init__(level=logging.WARNING)
        self.failures = 0
        self.slow_acquisitions = 0

    def emit(self, record):
        message = record.getMessage()
        if message.startswith('sqlite_lock_failure database=queue'):
            self.failures += 1
        elif message.startswith('sqlite_lock_wait database=queue'):
            self.slow_acquisitions += 1


def percentile(values, percent):
    """Nearest-rank percentile, milliseconds."""
    if not values:
        return None
    return round(sorted(values)[math.ceil(percent / 100 * len(values)) - 1] * 1000, 1)


def run_benchmark(*, clients=8, jobs=32, work_ms=50, timeout=30):
    """Ограниченный тест: только временная queue.db и имитация работы модели."""
    if not (1 <= clients <= 16 and 1 <= jobs <= 200 and 0 <= work_ms <= 1000 and 1 <= timeout <= 120):
        raise ValueError('clients 1–16, jobs 1–200, work_ms 0–1000, timeout 1–120')
    waits = []
    errors = []
    lock = threading.Lock()
    active = 0
    peak_active = 0
    peak_queued = 0
    queue_logger = logging.getLogger('services.queue_service')
    counter = LockCounter()
    queue_logger.addHandler(counter)
    try:
        with tempfile.TemporaryDirectory(prefix='botyararp-queue-load-') as folder:
            path = str(Path(folder) / 'queue.db')
            # Два независимых экземпляра, но в одном процессе, не кластер.
            queues = [SqliteGenerationQueue(path), SqliteGenerationQueue(path)]
            start = time.monotonic()

            def worker(i):
                nonlocal active, peak_active, peak_queued
                queue = queues[i % len(queues)]
                task = f'load_{i}'
                started = time.monotonic()
                entered = False
                try:
                    ready, _ = queue.enqueue(task)
                    snap = queue.snapshot()
                    with lock:
                        peak_queued = max(peak_queued, snap['queued'])
                    if not ready.wait(timeout):
                        raise TimeoutError('queue wait timed out')
                    wait = time.monotonic() - started
                    with lock:
                        waits.append(wait)
                        active += 1
                        entered = True
                        peak_active = max(peak_active, active)
                    time.sleep(work_ms / 1000)
                except Exception as exc:
                    with lock:
                        errors.append(type(exc).__name__)
                finally:
                    if entered:
                        with lock:
                            active -= 1
                    try:
                        queue.dequeue(task)
                    except Exception as exc:
                        with lock:
                            errors.append(type(exc).__name__)

            with ThreadPoolExecutor(max_workers=clients) as pool:
                futures = [pool.submit(worker, i) for i in range(jobs)]
                for future in as_completed(futures):
                    future.result()
            remaining = queues[0].snapshot()
            result = {
                'scope': 'synthetic_sqlite_queue_two_instances_one_process',
                'clients': clients, 'jobs': jobs, 'work_ms': work_ms,
                'completed': len(waits), 'errors': len(errors),
                'peak_simulated_active': peak_active, 'peak_observed_queued': peak_queued,
                'queue_wait_ms_p50': percentile(waits, 50),
                'queue_wait_ms_p95': percentile(waits, 95),
                'sqlite_lock_failures': counter.failures,
                'sqlite_slow_lock_acquisitions': counter.slow_acquisitions,
                'remaining_running': remaining['running'], 'remaining_queued': remaining['queued'],
                'elapsed_ms': round((time.monotonic() - start) * 1000, 1),
            }
            result['ok'] = (result['completed'] == jobs and result['errors'] == 0
                            and result['peak_simulated_active'] <= 1
                            and remaining == {'running': 0, 'queued': 0})
            return result
    finally:
        queue_logger.removeHandler(counter)
        counter.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--clients', type=int, default=8)
    parser.add_argument('--jobs', type=int, default=32)
    parser.add_argument('--work-ms', type=int, default=50)
    parser.add_argument('--timeout', type=int, default=30)
    args = parser.parse_args()
    try:
        result = run_benchmark(clients=args.clients, jobs=args.jobs, work_ms=args.work_ms, timeout=args.timeout)
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())

"""Измерение нагрузки очереди и ошибок блокировок без данных диалога."""
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError

from app import _configure_sqlite
from services.chat_generation import _log_queue_snapshot
from services.queue_service import GenerationQueue, SqliteGenerationQueue
from services.sqlite_diagnostics import lock_kind
from tests.base import AppTestCase


class QueueSnapshotTests(unittest.TestCase):
    def test_in_memory_snapshot_tracks_promotion_and_cancellation(self):
        queue = GenerationQueue()
        self.assertEqual(queue.snapshot(), {'running': 0, 'queued': 0})
        queue.enqueue('private-user-chat-one')
        queue.enqueue('private-user-chat-two')
        self.assertEqual(queue.snapshot(), {'running': 1, 'queued': 1})
        queue.cancel('private-user-chat-two')
        self.assertEqual(queue.snapshot(), {'running': 1, 'queued': 1})
        queue.dequeue('private-user-chat-one')
        self.assertEqual(queue.snapshot(), {'running': 1, 'queued': 0})
        queue.dequeue('private-user-chat-two')
        self.assertEqual(queue.snapshot(), {'running': 0, 'queued': 0})

    def test_sqlite_snapshot_shared_between_instances(self):
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / 'queue.db')
            a, b = SqliteGenerationQueue(path), SqliteGenerationQueue(path)
            try:
                a.enqueue('first')
                b.enqueue('second')
                self.assertEqual(a.snapshot(), {'running': 1, 'queued': 1})
                self.assertEqual(b.snapshot(), {'running': 1, 'queued': 1})
                b.dequeue('second')
                a.dequeue('first')
                self.assertEqual(b.snapshot(), {'running': 0, 'queued': 0})
            finally:
                b.dequeue('second')
                a.dequeue('first')

    def test_lock_kind_does_not_guess_from_message(self):
        self.assertIsNone(lock_kind(sqlite3.OperationalError('database is locked')))
        self.assertIsNone(lock_kind(ValueError('database is locked')))

    def test_queue_lock_failure_and_wait_are_reported_without_sql(self):
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / 'queue.db')
            queue = SqliteGenerationQueue(path)
            blocker = sqlite3.connect(path)
            blocker.execute('BEGIN IMMEDIATE')
            try:
                with self.assertLogs('services.queue_service', level='WARNING') as logs:
                    with self.assertRaises(sqlite3.OperationalError):
                        with queue._connect() as conn:
                            conn.execute('PRAGMA busy_timeout=0')
                            queue._begin_immediate(conn)
                self.assertIn('sqlite_lock_failure database=queue kind=busy', '\n'.join(logs.output))
                self.assertNotIn('BEGIN IMMEDIATE', '\n'.join(logs.output))
            finally:
                blocker.rollback()
                blocker.close()

            # Моделируем медленное успешное получение write-lock без тайминговых гонок.
            with queue._connect() as conn, \
                 patch('services.queue_service.time.monotonic', side_effect=[10.0, 10.25]), \
                 self.assertLogs('services.queue_service', level='WARNING') as logs:
                queue._begin_immediate(conn)
            self.assertIn('sqlite_lock_wait database=queue wait_ms=250', '\n'.join(logs.output))

    def test_primary_db_busy_error_logged_without_query_or_parameters(self):
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / 'main.db')
            engine = create_engine(f'sqlite:///{path}', connect_args={'timeout': 0})
            _configure_sqlite(engine)
            with engine.begin() as conn:
                conn.execute(text('CREATE TABLE example (value TEXT)'))
            # Подготавливаем соединение до блокировки, чтобы PRAGMA не мешали тесту.
            conn = engine.connect()
            conn.exec_driver_sql('PRAGMA busy_timeout=0')
            blocker = sqlite3.connect(path)
            blocker.execute('BEGIN IMMEDIATE')
            try:
                with self.assertLogs('sqlite_diagnostics', level='WARNING') as logs:
                    with self.assertRaises(OperationalError):
                        conn.execute(text('INSERT INTO example VALUES (:value)'), {'value': 'PRIVATE_VALUE'})
                output = '\n'.join(logs.output)
                self.assertIn('sqlite_lock_failure database=main kind=busy', output)
                self.assertNotIn('PRIVATE_VALUE', output)
                self.assertNotIn('INSERT', output)
            finally:
                blocker.rollback()
                blocker.close()
                conn.close()
                engine.dispose()


class SnapshotBestEffortTests(AppTestCase):
    def test_snapshot_failure_is_nonfatal_and_does_not_log_exception_message(self):
        with patch('services.chat_generation.generation_queue.snapshot', side_effect=RuntimeError('SECRET')), \
             patch.object(self.app.logger, 'warning') as warning:
            _log_queue_snapshot(self.app, 'enqueued')
        self.assertNotIn('SECRET', repr(warning.call_args_list))
        self.assertIn('generation_queue_snapshot_failed', repr(warning.call_args_list))

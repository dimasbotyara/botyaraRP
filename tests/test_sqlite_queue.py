"""SQLite-очередь генерации (аудит п. 21): взаимное исключение и отмена
между «процессами» (два экземпляра на одном файле), восстановление
после смерти исполнителя."""
import sqlite3
import tempfile
import threading
import time
import unittest

from services.queue_service import SqliteGenerationQueue


class SqliteQueueTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        self.path = self.tempdir.name + '/queue.db'
        # Два независимых экземпляра = два процесса приложения
        self.a = SqliteGenerationQueue(self.path)
        self.b = SqliteGenerationQueue(self.path)

    def tearDown(self):
        for task in ('1_1_a', '1_1_b', '1_2_c', '2_1_d'):
            self.b.dequeue(task)
            self.a.dequeue(task)

    def test_single_runner_across_processes(self):
        ready_a, _ = self.a.enqueue('1_1_a')
        ready_b, _ = self.b.enqueue('1_1_b')
        self.assertTrue(ready_a.wait(2))
        self.assertFalse(ready_b.is_set())
        self.assertEqual(self.b.get_position('1_1_b'), 1)
        self.assertEqual(self.a.get_position('1_1_a'), 0)
        self.assertEqual(self.b.queue_size(), 1)

        self.a.dequeue('1_1_a')
        self.assertTrue(ready_b.wait(2), 'после освобождения очередь должна продвинуться в другом процессе')
        self.assertEqual(self.a.get_position('1_1_a'), -1)

    def test_cancel_visible_across_processes(self):
        _, cancel_a = self.a.enqueue('1_1_a')
        _, cancel_b = self.b.enqueue('1_1_b')
        self.assertEqual(self.b.cancel_by_prefix('1_1_'), 2)
        self.assertTrue(cancel_a.wait(2))
        self.assertTrue(cancel_b.wait(2))
        self.assertTrue(self.a.is_cancelled('1_1_a'))

    def test_cancel_exact_task(self):
        _, cancel_a = self.a.enqueue('1_1_a')
        _, cancel_b = self.b.enqueue('1_2_c')
        self.assertTrue(self.b.cancel('1_2_c'))
        self.assertTrue(cancel_b.wait(2))
        self.assertFalse(cancel_a.is_set())

    def test_prefix_underscore_is_not_wildcard(self):
        self.a.enqueue('1_1_a')
        self.b.enqueue('2_1_d')
        # '1_1_' не должен матчить '2_1_d' (LIKE сделал бы '_' джокером)
        self.assertEqual(self.a.cancel_by_prefix('1_1_'), 1)
        self.assertFalse(self.b.is_cancelled('2_1_d'))

    def test_stale_runner_is_recovered(self):
        # Имитируем умерший процесс: живая на вид задача с древним heartbeat
        with sqlite3.connect(self.path) as conn:
            conn.execute(
                "INSERT INTO generation_queue (task_id, status, cancel_requested, created_at, heartbeat) "
                "VALUES ('dead', 'running', 0, ?, ?)", (time.time() - 100, time.time() - 100))
        ready, _ = self.b.enqueue('1_1_a')
        self.assertTrue(ready.wait(2), 'зависшая задача должна быть убрана по heartbeat')
        self.assertEqual(self.b.get_position('1_1_a'), 0)

    def test_state_survives_restart(self):
        self.a.enqueue('1_1_a')
        # «Перезапуск» процесса B
        fresh = SqliteGenerationQueue(self.path)
        self.assertEqual(fresh.get_position('1_1_a'), 0)
        self.assertEqual(fresh.cancel_by_prefix('1_1_'), 1)
        self.assertTrue(self.a.is_cancelled('1_1_a'))

    def test_dequeue_removes_queued_task(self):
        self.a.enqueue('1_1_a')
        self.b.enqueue('1_1_b')
        self.b.dequeue('1_1_b')  # клиент ушёл, пока стоял в очереди
        self.assertEqual(self.a.queue_size(), 0)
        self.assertEqual(self.b.get_position('1_1_b'), -1)
        self.a.dequeue('1_1_a')
        ready_c, _ = self.b.enqueue('1_2_c')
        self.assertTrue(ready_c.wait(2))

    def test_concurrent_enqueue_single_winner(self):
        results = []
        queues = []
        barrier = threading.Barrier(4)

        def worker(i):
            queue = SqliteGenerationQueue(self.path)
            queues.append((queue, f'1_1_{i}'))
            barrier.wait()
            ready, _ = queue.enqueue(f'1_1_{i}')
            results.append((f'1_1_{i}', ready.wait(2)))

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(5)
        try:
            winners = [task for task, ready in results if ready]
            self.assertEqual(len(winners), 1, f'ровно один исполнитель, получили {results}')
        finally:
            for queue, task in queues:
                queue.dequeue(task)


if __name__ == '__main__':
    unittest.main()

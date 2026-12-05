"""Проверки безопасной изолированной нагрузки очереди."""
import unittest

from tools.queue_load import percentile, run_benchmark


class QueueLoadTests(unittest.TestCase):
    def test_benchmark_cleans_up_and_enforces_single_active_task(self):
        result = run_benchmark(clients=3, jobs=6, work_ms=5, timeout=5)
        self.assertTrue(result['ok'], result)
        self.assertEqual(result['completed'], 6)
        self.assertEqual(result['peak_simulated_active'], 1)
        self.assertEqual(result['remaining_running'], 0)
        self.assertEqual(result['remaining_queued'], 0)
        self.assertGreaterEqual(result['queue_wait_ms_p95'], result['queue_wait_ms_p50'])

    def test_parameter_bounds_and_percentile(self):
        for kwargs in ({'clients': 0}, {'jobs': 201}, {'work_ms': -1}, {'timeout': 121}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                run_benchmark(**kwargs)
        self.assertIsNone(percentile([], 95))
        self.assertEqual(percentile([.3, .1, .2], 50), 200.0)

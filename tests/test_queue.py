import unittest

from services.queue_service import GenerationQueue


class QueueTests(unittest.TestCase):
    def test_positions_and_cancel_all_for_chat(self):
        queue = GenerationQueue()
        first, first_cancel = queue.enqueue('1_2_a')
        second, second_cancel = queue.enqueue('1_2_b')
        third, third_cancel = queue.enqueue('1_3_c')
        self.assertTrue(first.is_set())
        self.assertFalse(second.is_set())
        self.assertEqual(queue.get_position('1_2_b'), 1)
        self.assertEqual(queue.cancel_by_prefix('1_2_'), 2)
        self.assertTrue(first_cancel.is_set())
        self.assertTrue(second_cancel.is_set())
        self.assertFalse(third_cancel.is_set())
        queue.dequeue('1_2_a')
        self.assertTrue(second.is_set())
        queue.dequeue('1_2_b')
        self.assertTrue(third.is_set())
        queue.dequeue('1_3_c')
        self.assertEqual(queue.get_position('1_2_a'), -1)
        self.assertEqual(queue.queue_size(), 0)

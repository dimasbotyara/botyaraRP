"""Потоковая генерация: частичный ответ при обрыве, структурированные
ошибки, создание чатов только по POST, уникальные номера (аудит пп. 11,
16, 17, 25)."""
import json
import unittest
from unittest.mock import patch

from models import Chat, Message, db
from services.llm_service import LLMError
from tests.base import AppTestCase


def sse_events(response):
    events = []
    for line in response.get_data(as_text=True).splitlines():
        if line.startswith('data: '):
            payload = line[6:]
            if payload != '[DONE]':
                events.append(json.loads(payload))
    return events


class StreamPersistenceTests(AppTestCase):
    def setUp(self):
        super().setUp()
        self.uid = self.make_user('alice')
        self.cid = self.make_character(self.uid)
        self.chat_id = self.make_chat(self.uid, self.cid)
        self.add_message(self.chat_id, 'user', 'Hello')
        self.set_model()
        self.login('alice')

    def test_generation_logs_timings_without_chat_content(self):
        def fake_stream(messages, model, cancel_flag=None, max_tokens=2048, **kwargs):
            yield 'PRIVATE_MODEL_REPLY'

        with patch('routes.chat.stream_chat_completion', fake_stream), \
             patch.object(self.app.logger, 'info') as info_log:
            response = self.client.get(f'/chat/generate/{self.chat_id}', buffered=True)

        logs = repr(info_log.call_args_list)
        self.assertIn('generation_queued task_ref=', logs)
        self.assertIn('generation_started task_ref=', logs)
        self.assertIn('queue_wait_ms=', logs)
        self.assertIn('generation_ms=', logs)
        self.assertIn('generation_queue_snapshot phase=%s running=%d queued=%d', logs)
        self.assertIn("'enqueued'", logs)
        self.assertIn("'dequeued'", logs)
        self.assertIn("'completed'", logs)
        self.assertNotIn('Hello', logs)
        self.assertNotIn('PRIVATE_MODEL_REPLY', logs)
        self.assertIn('PRIVATE_MODEL_REPLY', response.get_data(as_text=True))

    def test_snapshot_failure_does_not_break_generation(self):
        def fake_stream(*args, **kwargs):
            yield 'successful response'

        with patch('routes.chat.stream_chat_completion', fake_stream), \
             patch('services.chat_generation.generation_queue.snapshot', side_effect=RuntimeError('SECRET')), \
             patch.object(self.app.logger, 'warning') as warning:
            response = self.client.get(f'/chat/generate/{self.chat_id}', buffered=True)
        events = sse_events(response)
        self.assertTrue(any(event.get('done') for event in events))
        self.assertTrue(any(event.get('chunk') == 'successful response' for event in events))
        self.assertNotIn('SECRET', repr(warning.call_args_list))
        self.assertEqual(warning.call_count, 2)

    def test_partial_response_saved_on_client_disconnect(self):
        def slow_stream(messages, model, cancel_flag=None, max_tokens=2048, **kwargs):
            yield 'Partial answer'
            yield 'more text that never arrives'

        with patch('routes.chat.stream_chat_completion', slow_stream):
            response = self.client.get(f'/chat/generate/{self.chat_id}', buffered=False)
            # Читаем первый фрагмент и «обрываем соединение»
            first = next(response.response)
            self.assertIn(b'Partial answer', first)
            response.close()

        with self.app.app_context():
            msg = Message.query.filter_by(chat_id=self.chat_id, role='assistant').one()
            self.assertEqual(msg.content, 'Partial answer')
            self.assertTrue(msg.is_cancelled)

    def test_llm_error_reported_separately_and_partial_saved(self):
        def failing_stream(messages, model, cancel_flag=None, max_tokens=2048, **kwargs):
            yield 'Real model text'
            raise LLMError('LM Studio недоступна')

        with patch('routes.chat.stream_chat_completion', failing_stream):
            response = self.client.get(f'/chat/generate/{self.chat_id}', buffered=True)

        events = sse_events(response)
        errors = [e['error'] for e in events if 'error' in e]
        self.assertEqual(errors, ['LM Studio недоступна'])
        self.assertFalse(any(e.get('done') for e in events))
        with self.app.app_context():
            msg = Message.query.filter_by(chat_id=self.chat_id, role='assistant').one()
            self.assertEqual(msg.content, 'Real model text')
            self.assertTrue(msg.is_cancelled)
            self.assertNotIn('недоступна', msg.content)

    def test_error_before_any_text_saves_nothing(self):
        def failing_stream(messages, model, cancel_flag=None, max_tokens=2048, **kwargs):
            raise LLMError('нет соединения')
            yield  # pragma: no cover

        with patch('routes.chat.stream_chat_completion', failing_stream):
            response = self.client.get(f'/chat/generate/{self.chat_id}', buffered=True)
        events = sse_events(response)
        self.assertIn('нет соединения', [e.get('error') for e in events])
        with self.app.app_context():
            self.assertEqual(Message.query.filter_by(chat_id=self.chat_id, role='assistant').count(), 0)

    def test_done_event_contains_created_at(self):
        def fake_stream(messages, model, cancel_flag=None, max_tokens=2048, **kwargs):
            yield 'ok'

        with patch('routes.chat.stream_chat_completion', fake_stream), \
             patch('routes.chat.generate_chat_title', return_value=''):
            response = self.client.get(f'/chat/generate/{self.chat_id}', buffered=True)
        done = [e for e in sse_events(response) if e.get('done')]
        self.assertEqual(len(done), 1)
        self.assertIn('created_at', done[0])
        self.assertIn('message_id', done[0])
        self.assertFalse(done[0]['cancelled'])

    def test_done_event_marks_explicit_cancel(self):
        """Явная остановка: done несёт cancelled=True — клиент сразу
        показывает бейдж «прервано» без перезагрузки."""
        import time

        from services.queue_service import generation_queue

        def cancelling_stream(messages, model, cancel_flag=None, max_tokens=2048, **kwargs):
            yield 'Часть ответа'
            # Имитируем POST /chat/cancel во время генерации
            generation_queue.cancel_by_prefix(f'{self.uid}_{self.chat_id}_')
            # SQLite-очередь доносит отмену через poller — ждём флаг
            for _ in range(60):
                if cancel_flag.is_set():
                    break
                time.sleep(0.05)
            yield 'ещё кусок'

        with patch('routes.chat.stream_chat_completion', cancelling_stream):
            response = self.client.get(f'/chat/generate/{self.chat_id}', buffered=True)
        events = sse_events(response)
        done = [e for e in events if e.get('done')]
        self.assertEqual(len(done), 1)
        self.assertTrue(done[0]['cancelled'])
        with self.app.app_context():
            msg = Message.query.filter_by(chat_id=self.chat_id, role='assistant').one()
            self.assertTrue(msg.is_cancelled)
            self.assertIn('Генерация отменена', msg.content)


class ChatCreationTests(AppTestCase):
    def setUp(self):
        super().setUp()
        self.uid = self.make_user('alice')
        self.cid = self.make_character(self.uid, first_message='Привет!')
        self.login('alice')

    def test_get_page_does_not_create_chats(self):
        response = self.client.get(f'/chat/character/{self.cid}')
        self.assertEqual(response.status_code, 200)
        with self.app.app_context():
            self.assertEqual(Chat.query.count(), 0)
            self.assertEqual(Message.query.count(), 0)
        self.assertIn('Начать чат', response.get_data(as_text=True))

    def test_start_post_creates_chat_with_greeting_flag(self):
        response = self.client.post(f'/chat/start/{self.cid}')
        self.assertEqual(response.status_code, 302)
        with self.app.app_context():
            chat = Chat.query.one()
            msg = Message.query.one()
            self.assertEqual(msg.chat_id, chat.id)
            self.assertTrue(msg.is_greeting)
            self.assertEqual(msg.content, 'Привет!')

    def test_chat_numbers_unique_after_deletion(self):
        ids = []
        for _ in range(2):
            response = self.client.post(f'/chat/create/{self.cid}')
            ids.append(response.json['chat_id'])
        self.client.post(f'/chat/delete/{ids[1]}')
        response = self.client.post(f'/chat/create/{self.cid}')
        ids.append(response.json['chat_id'])
        with self.app.app_context():
            titles = [db.session.get(Chat, i).title for i in (ids[0], ids[2])]
            self.assertNotEqual(titles[0], titles[1])

    def test_get_page_with_chats_renders_messages(self):
        self.client.post(f'/chat/start/{self.cid}')
        response = self.client.get(f'/chat/character/{self.cid}')
        self.assertEqual(response.status_code, 200)
        self.assertIn('Привет!', response.get_data(as_text=True))


if __name__ == '__main__':
    unittest.main()

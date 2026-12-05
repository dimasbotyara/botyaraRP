"""Тесты сборки промпта и транспорта LLM (аудит пп. 12, 22–25)."""
import threading
import unittest
from unittest.mock import patch

import requests

from models import Character, Chat, Message, SiteSettings, User, db
from services.llm_service import (
    LLMError,
    build_messages,
    estimate_tokens,
    fix_role_alternation,
    stream_chat_completion,
)
from tests.base import AppTestCase


class TokenEstimateTests(unittest.TestCase):
    def test_estimate_accounts_for_russian_and_english_text(self):
        russian = 'я' * 1500
        english = 'a' * 1500
        self.assertEqual(estimate_tokens(russian), 1000)
        self.assertEqual(estimate_tokens(english), 375)
        self.assertGreater(estimate_tokens(russian), estimate_tokens(english))

    def test_empty_and_mixed_text(self):
        self.assertEqual(estimate_tokens(''), 0)
        self.assertGreaterEqual(estimate_tokens('Привет, hello! 123'), 1)


class FixRoleAlternationTests(unittest.TestCase):
    def test_merges_consecutive_roles_without_fake_messages(self):
        history = [
            {'role': 'user', 'content': 'a'},
            {'role': 'user', 'content': 'b'},
            {'role': 'assistant', 'content': 'c'},
            {'role': 'assistant', 'content': 'd'},
            {'role': 'user', 'content': 'e'},
        ]
        fixed = fix_role_alternation(history)
        self.assertEqual([m['role'] for m in fixed], ['user', 'assistant', 'user'])
        self.assertEqual(fixed[0]['content'], 'a\n\nb')
        self.assertEqual(fixed[1]['content'], 'c\n\nd')
        self.assertNotIn('...', [m['content'] for m in fixed])

    def test_strips_leading_and_trailing_assistant(self):
        history = [
            {'role': 'assistant', 'content': 'greeting'},
            {'role': 'user', 'content': 'hi'},
            {'role': 'assistant', 'content': 'dangling'},
        ]
        fixed = fix_role_alternation(history)
        self.assertEqual(fixed, [{'role': 'user', 'content': 'hi'}])

    def test_empty(self):
        self.assertEqual(fix_role_alternation([]), [])


class BuildMessagesTests(AppTestCase):
    def setUp(self):
        super().setUp()
        self.uid = self.make_user('alice')
        self.cid = self.make_character(self.uid, name='Hero', first_message='Привет, путник!')
        self.chat_id = self.make_chat(self.uid, self.cid)

    def _build(self):
        with self.app.app_context():
            chat = db.session.get(Chat, self.chat_id)
            user = db.session.get(User, self.uid)
            char = db.session.get(Character, self.cid)
            settings = SiteSettings.get_settings()
            return build_messages(chat, user, char, settings)

    def test_greeting_flag_skips_even_after_greeting_edit(self):
        self.add_message(self.chat_id, 'assistant', 'Привет, путник!', is_greeting=True)
        self.add_message(self.chat_id, 'user', 'Как дела?')
        with self.app.app_context():
            db.session.get(Character, self.cid).first_message = 'Новое приветствие!'
            db.session.commit()
        messages, _ = self._build()
        contents = [m['content'] for m in messages]
        self.assertNotIn('Привет, путник!', contents)
        self.assertEqual(messages[-1], {'role': 'user', 'content': 'Как дела?'})

    def test_response_reserve_is_kept(self):
        with self.app.app_context():
            s = SiteSettings.get_settings()
            s.context_size = 1000
            s.max_response_tokens = 400
            s.global_system_prompt = ''
            db.session.commit()
        # Кириллическая эвристика: история больше оставшегося бюджета,
        # старое сообщение должно быть вытеснено, резерв ответа сохранён.
        self.add_message(self.chat_id, 'user', 'я' * 800)  # ~534 токена
        self.add_message(self.chat_id, 'assistant', 'я' * 400)  # ~267
        self.add_message(self.chat_id, 'user', 'я' * 100)  # ~67
        messages, total = self._build()
        self.assertLessEqual(total, 1000 - 400)
        self.assertEqual(messages[-1]['content'], 'я' * 100)
        self.assertNotIn('я' * 800, [m['content'] for m in messages])

    def test_oversized_system_prompt_raises_clear_error(self):
        with self.app.app_context():
            s = SiteSettings.get_settings()
            s.context_size = 1024
            s.max_response_tokens = 512
            s.global_system_prompt = 'q' * 4000
            db.session.commit()
        with self.assertRaises(ValueError) as ctx:
            self._build()
        self.assertIn('контекст', str(ctx.exception))

    def test_alternation_applied_to_history(self):
        self.add_message(self.chat_id, 'user', 'one')
        self.add_message(self.chat_id, 'user', 'two')
        messages, _ = self._build()
        self.assertEqual([m['role'] for m in messages], ['system', 'user'])
        self.assertEqual(messages[1]['content'], 'one\n\ntwo')


class StreamTransportTests(AppTestCase):
    def setUp(self):
        super().setUp()
        self.set_model()

    def test_connection_error_is_structured(self):
        with self.app.app_context():
            with patch('services.llm_service.requests.post',
                       side_effect=requests.exceptions.ConnectionError('refused')):
                with self.assertRaises(LLMError):
                    list(stream_chat_completion([{'role': 'user', 'content': 'hi'}], 'mock'))

    def test_api_error_is_structured(self):
        class Resp:
            status_code = 500
            text = 'boom'
            def close(self):
                pass
        with self.app.app_context():
            with patch('services.llm_service.requests.post', return_value=Resp()):
                with self.assertRaises(LLMError) as ctx:
                    list(stream_chat_completion([{'role': 'user', 'content': 'hi'}], 'mock'))
        self.assertIn('500', str(ctx.exception))

    def test_cancel_closes_transport_without_waiting_for_timeout(self):
        closed = threading.Event()

        class SlowResp:
            status_code = 200
            def iter_lines(self):
                # «Зависший» ответ: строки не приходят, пока соединение не закрыто
                closed.wait(5)
                return iter([])
            def close(self):
                closed.set()

        cancel = threading.Event()
        result = []
        errors = []

        def consume():
            try:
                with self.app.app_context():
                    for chunk in stream_chat_completion(
                            [{'role': 'user', 'content': 'hi'}], 'mock', cancel_flag=cancel):
                        result.append(chunk)
            except Exception as e:
                errors.append(e)

        with patch('services.llm_service.requests.post', return_value=SlowResp()):
            worker = threading.Thread(target=consume)
            worker.start()
            threading.Event().wait(0.1)
            cancel.set()
            worker.join(timeout=3)

        self.assertFalse(worker.is_alive(), 'отмена должна прерывать зависший запрос')
        self.assertTrue(closed.is_set(), 'соединение должно быть закрыто watcher-ом')
        self.assertEqual(errors, [])
        self.assertEqual(result, [])


class StreamUsageTests(AppTestCase):
    """Фактические токены модели из usage потока (план, этап 5)."""

    def setUp(self):
        super().setUp()
        self.set_model()

    def test_usage_sink_requested_and_filled(self):
        captured = {}

        class Resp:
            status_code = 200
            text = ''

            def iter_lines(self):
                return iter([
                    b'data: {"choices":[{"delta":{"content":"Hi"}}]}',
                    # Финальный чанк usage: choices пустой (формат OpenAI).
                    b'data: {"choices":[],"usage":{"prompt_tokens":120,'
                    b'"completion_tokens":9,"total_tokens":129}}',
                    b'data: [DONE]',
                ])

            def close(self):
                pass

        def fake_post(url, json=None, **kwargs):
            captured['payload'] = json
            return Resp()

        sink = {}
        with self.app.app_context():
            with patch('services.llm_service.requests.post', side_effect=fake_post):
                chunks = list(stream_chat_completion(
                    [{'role': 'user', 'content': 'hi'}], 'mock', usage_sink=sink))

        self.assertEqual(chunks, ['Hi'], 'чанк с пустым choices не должен ронять поток')
        self.assertEqual(captured['payload'].get('stream_options'), {'include_usage': True})
        self.assertEqual(
            sink,
            {'prompt_tokens': 120, 'completion_tokens': 9, 'total_tokens': 129},
        )

    def test_stream_options_fallback_on_400(self):
        """Сервер без stream_options: один повтор без параметра, генерация живёт."""
        payloads = []

        class Resp400:
            status_code = 400
            text = 'unknown field: stream_options'

            def iter_lines(self):
                return iter([])

            def close(self):
                pass

        class Resp200:
            status_code = 200
            text = ''

            def iter_lines(self):
                return iter([b'data: [DONE]'])

            def close(self):
                pass

        def fake_post(url, json=None, **kwargs):
            # Копия: ретрай мутирует payload (pop stream_options).
            payloads.append(dict(json))
            return Resp400() if len(payloads) == 1 else Resp200()

        sink = {}
        with self.app.app_context():
            with patch('services.llm_service.requests.post', side_effect=fake_post):
                list(stream_chat_completion(
                    [{'role': 'user', 'content': 'hi'}], 'mock', usage_sink=sink))

        self.assertEqual(len(payloads), 2, '400 на stream_options должен давать ровно один повтор')
        self.assertIn('stream_options', payloads[0])
        self.assertNotIn('stream_options', payloads[1])
        self.assertEqual(sink, {}, 'без usage в ответе sink остаётся пустым')

    def test_usage_not_requested_without_sink(self):
        captured = {}

        class Resp:
            status_code = 200
            text = ''

            def iter_lines(self):
                return iter([b'data: [DONE]'])

            def close(self):
                pass

        def fake_post(url, json=None, **kwargs):
            captured['payload'] = json
            return Resp()

        with self.app.app_context():
            with patch('services.llm_service.requests.post', side_effect=fake_post):
                list(stream_chat_completion([{'role': 'user', 'content': 'hi'}], 'mock'))

        self.assertNotIn('stream_options', captured['payload'])

    def test_usage_against_real_fake_server(self):
        """Сквозная проверка транспорта: реальный HTTP + заглушка LM Studio.

        Заглушка отдаёт usage-чанк только если запрошен include_usage, —
        значит sink заполняется именно благодаря stream_options.
        """
        from tests.fake_lm_studio import Handler, ThreadingHTTPServer

        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with self.app.app_context():
                settings = SiteSettings.get_settings()
                settings.lm_studio_host = '127.0.0.1'
                settings.lm_studio_port = port
                db.session.commit()
                SiteSettings.invalidate_cache()

                sink = {}
                chunks = list(stream_chat_completion(
                    [{'role': 'user', 'content': 'hi'}], 'demo-model', usage_sink=sink))

                self.assertTrue(chunks, 'заглушка должна отдать текст ответа')
                self.assertIn('prompt_tokens', sink)
                self.assertIn('completion_tokens', sink)
                self.assertGreater(sink['completion_tokens'], 0)
        finally:
            server.shutdown()
            server.server_close()


if __name__ == '__main__':
    unittest.main()

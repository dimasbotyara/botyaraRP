import json
import tempfile
import unittest
from unittest.mock import patch

from flask import has_app_context

from app import create_app
from config import Config
from models import Ban, Character, Chat, Message, SiteSettings, User, db


class ChatTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        with patch.object(Config, 'SQLALCHEMY_DATABASE_URI', 'sqlite:///' + self.tempdir.name + '/test.db'), \
             patch.object(Config, 'UPLOAD_FOLDER', self.tempdir.name + '/uploads'), \
             patch.object(Config, 'LEGACY_UPLOAD_FOLDER', self.tempdir.name + '/legacy-static/uploads'):
            self.app = create_app()
        self.app.config.update(TESTING=True, WTF_CSRF_ENABLED=False)
        with self.app.app_context():
            user = User(username='alice')
            user.set_password('password')
            other = User(username='bob')
            other.set_password('password')
            db.session.add_all([user, other])
            db.session.flush()
            public = Character(name='Public', creator_id=user.id)
            private = Character(name='Private', creator_id=other.id, is_private=True)
            second = Character(name='Second', creator_id=user.id)
            db.session.add_all([public, private, second])
            db.session.flush()
            chat = Chat(user_id=user.id, character_id=public.id, title='Test')
            foreign_chat = Chat(user_id=user.id, character_id=second.id, title='Other')
            db.session.add_all([chat, foreign_chat])
            db.session.flush()
            db.session.add(Message(chat_id=chat.id, role='user', content='Hello'))
            db.session.add(Message(chat_id=foreign_chat.id, role='user', content='SECRET OTHER CHAT'))
            SiteSettings.get_settings().rp_model = 'mock'
            db.session.commit()
            self.chat_id, self.private_id = chat.id, private.id
            self.public_id, self.foreign_chat_id = public.id, foreign_chat.id
        self.client = self.app.test_client()
        response = self.client.post('/auth/login', data={'username': 'alice', 'password': 'password'})
        self.assertEqual(response.status_code, 302)

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.drop_all()

    def test_stream_context_and_persistence(self):
        def fake_stream(*args, **kwargs):
            self.assertTrue(has_app_context())
            yield 'Hello'
            yield ' world'
        with patch('routes.chat.stream_chat_completion', fake_stream):
            response = self.client.get(f'/chat/generate/{self.chat_id}', buffered=True)
        events = [line[6:] for line in response.get_data(as_text=True).splitlines() if line.startswith('data: ')]
        data = [json.loads(event) for event in events if event != '[DONE]']
        self.assertEqual(''.join(event.get('chunk', '') for event in data), 'Hello world')
        self.assertTrue(any(event.get('done') for event in data))
        self.assertFalse(any(event.get('error') for event in data))
        with self.app.app_context():
            self.assertEqual(Message.query.filter_by(chat_id=self.chat_id, role='assistant').one().content, 'Hello world')

    def test_disconnected_queued_stream_is_removed(self):
        from services.queue_service import generation_queue
        generation_queue.enqueue('test-blocker')
        try:
            response = self.client.get(f'/chat/generate/{self.chat_id}', buffered=False)
            self.assertEqual(generation_queue.queue_size(), 1)
            response.close()
            self.assertEqual(generation_queue.queue_size(), 0)
        finally:
            generation_queue.dequeue('test-blocker')

    def test_prompt_build_failure_is_reported(self):
        with patch('routes.chat.build_messages', side_effect=ValueError('bad prompt')):
            response = self.client.get(f'/chat/generate/{self.chat_id}', buffered=True)
        self.assertIn('bad prompt', response.get_data(as_text=True))

    def test_cannot_create_chat_for_another_users_private_character(self):
        response = self.client.post(f'/chat/create/{self.private_id}')
        self.assertEqual(response.status_code, 403)
        with self.app.app_context():
            self.assertEqual(Chat.query.filter_by(character_id=self.private_id).count(), 0)

    def test_chat_id_must_match_character(self):
        response = self.client.get(f'/chat/character/{self.public_id}?chat_id={self.foreign_chat_id}')
        self.assertEqual(response.status_code, 200)
        self.assertNotIn('SECRET OTHER CHAT', response.get_data(as_text=True))
        self.assertIn('Hello', response.get_data(as_text=True))

    def test_regenerate_does_not_delete_greeting_without_user_message(self):
        with self.app.app_context():
            Message.query.filter_by(chat_id=self.chat_id).delete()
            db.session.add(Message(chat_id=self.chat_id, role='assistant', content='Greeting'))
            db.session.commit()
        response = self.client.post(f'/chat/regenerate/{self.chat_id}')
        self.assertEqual(response.status_code, 400)
        with self.app.app_context():
            self.assertEqual(Message.query.filter_by(chat_id=self.chat_id).one().content, 'Greeting')

    def test_regenerate_keeps_last_answer_as_variant_base(self):
        """План, этап 5: старый ответ не удаляется, а становится основным
        вариантом; новая генерация добавляет вариант с variant_of."""
        with self.app.app_context():
            answer = Message(chat_id=self.chat_id, role='assistant', content='answer')
            db.session.add(answer)
            db.session.commit()
            answer_id = answer.id
        response = self.client.post(f'/chat/regenerate/{self.chat_id}')
        self.assertEqual(response.json['deleted_message_id'], answer_id)
        self.assertEqual(response.json['variant_base_id'], answer_id)
        with self.app.app_context():
            self.assertIsNotNone(db.session.get(Message, answer_id))
            self.assertEqual(Message.query.filter_by(chat_id=self.chat_id, role='user').count(), 1)
        # Повторный вызов (генерация не удалась) снова готовит вариант —
        # старый ответ при этом по-прежнему не удаляется.
        again = self.client.post(f'/chat/regenerate/{self.chat_id}').json
        self.assertEqual(again['variant_base_id'], answer_id)
        with self.app.app_context():
            self.assertIsNotNone(db.session.get(Message, answer_id))

    def test_token_limit_is_disabled_by_default(self):
        self.assertFalse(self.app.config.get('TOKEN_LIMIT_ENABLED'))
        with self.app.app_context():
            user = User.query.filter_by(username='alice').one()
            user.token_limit_per_hour = 0
            db.session.commit()
        self.assertEqual(self.client.post(f'/chat/regenerate/{self.chat_id}').status_code, 200)
        def fake_stream(*args, **kwargs):
            yield 'Ok'
        with patch('routes.chat.stream_chat_completion', fake_stream):
            resp = self.client.get(f'/chat/generate/{self.chat_id}', buffered=True)
        self.assertNotIn('error', resp.get_data(as_text=True))

    def test_ban_and_token_limit_block_generation_and_regeneration(self):
        self.app.config['TOKEN_LIMIT_ENABLED'] = True
        with self.app.app_context():
            user = User.query.filter_by(username='alice').one()
            user.token_limit_per_hour = 0
            db.session.commit()
        self.assertEqual(self.client.post(f'/chat/send/{self.chat_id}', json={'message': 'hi'}).status_code, 429)
        self.assertEqual(self.client.post(f'/chat/regenerate/{self.chat_id}').status_code, 429)
        self.assertIn('error', self.client.get(f'/chat/generate/{self.chat_id}').get_data(as_text=True))
        with self.app.app_context():
            user = User.query.filter_by(username='alice').one()
            user.token_limit_per_hour = 32000
            db.session.add(Ban(user_id=user.id, is_permanent=True))
            db.session.commit()
        self.assertEqual(self.client.post(f'/chat/regenerate/{self.chat_id}').status_code, 403)
        self.assertIn('error', self.client.get(f'/chat/generate/{self.chat_id}').get_data(as_text=True))

    def test_failed_or_unconfigured_model_charges_zero_tokens(self):
        from datetime import datetime, timedelta

        from services.llm_service import LLMError
        self.app.config['TOKEN_LIMIT_ENABLED'] = True
        with self.app.app_context():
            user = User.query.filter_by(username='alice').one()
            user.tokens_used_this_hour = 0
            user.token_usage_reset_at = datetime.utcnow() + timedelta(hours=1)
            SiteSettings.get_settings().rp_model = ''
            db.session.commit()
            SiteSettings.invalidate_cache()

        # Отправка сообщения при отключённой модели не должна списывать токены
        res = self.client.post(f'/chat/send/{self.chat_id}', json={'message': 'привет'})
        self.assertEqual(res.status_code, 200)
        gen = self.client.get(f'/chat/generate/{self.chat_id}', buffered=True)
        self.assertIn('error', gen.get_data(as_text=True))
        with self.app.app_context():
            user = User.query.filter_by(username='alice').one()
            self.assertEqual(user.tokens_used_this_hour, 0)
            SiteSettings.get_settings().rp_model = 'mock'
            db.session.commit()
            SiteSettings.invalidate_cache()

        # Ошибка модели до получения ответа тоже не должна списывать токены
        def failing_stream(*args, **kwargs):
            raise LLMError('LM Studio offline')
            yield  # pragma: no cover

        with patch('routes.chat.stream_chat_completion', failing_stream):
            gen2 = self.client.get(f'/chat/generate/{self.chat_id}', buffered=True)
            self.assertIn('LM Studio offline', gen2.get_data(as_text=True))
        with self.app.app_context():
            user = User.query.filter_by(username='alice').one()
            self.assertEqual(user.tokens_used_this_hour, 0)

        # После успешного ответа токены списываются
        def ok_stream(*args, **kwargs):
            yield 'Ответ модели'

        with patch('routes.chat.stream_chat_completion', ok_stream):
            gen3 = self.client.get(f'/chat/generate/{self.chat_id}', buffered=True)
            self.assertIn('Ответ модели', gen3.get_data(as_text=True))
        with self.app.app_context():
            user = User.query.filter_by(username='alice').one()
            self.assertGreater(user.tokens_used_this_hour, 0)

    def test_expired_token_usage_shows_zero(self):
        from datetime import datetime, timedelta
        self.app.config['TOKEN_LIMIT_ENABLED'] = True
        with self.app.app_context():
            user = User.query.filter_by(username='alice').one()
            user.tokens_used_this_hour = 700
            user.token_usage_reset_at = datetime.utcnow() - timedelta(days=60)
            db.session.commit()
            self.assertEqual(user.current_tokens_used, 0)
        html = self.client.get('/?panel=settings').get_data(as_text=True)
        self.assertIn('(использовано: 0)', html)
        self.assertNotIn('(использовано: 700)', html)

    def test_private_characters_not_in_public_leaderboard(self):
        response = self.client.get('/leaderboard/')
        self.assertEqual(response.status_code, 200)
        self.assertNotIn('Private', response.get_data(as_text=True))
        self.assertIn('Public', response.get_data(as_text=True))

    def test_local_redirects_only(self):
        self.client.post('/auth/logout')
        for target, expected in [('https://evil.example/', '/'), ('//evil.example/', '/'),
                                 ('/\\evil.example/', '/'), ('/leaderboard/', '/leaderboard/')]:
            response = self.client.post('/auth/login', query_string={'next': target},
                                        data={'username': 'alice', 'password': 'password'})
            self.assertEqual(response.location, expected)
            self.client.post('/auth/logout')

    def test_character_name_not_interpolated_into_javascript(self):
        with self.app.app_context():
            db.session.get(Character, self.public_id).name = "x');alert(1);//"
            db.session.commit()
        html = self.client.get('/').get_data(as_text=True)
        self.assertIn('this.dataset.name', html)
        self.assertNotIn("deleteCharacter(1, 'x", html)

    def test_edit_rejects_oversized_content(self):
        with self.app.app_context():
            message_id = Message.query.filter_by(chat_id=self.chat_id, role='user').one().id
        response = self.client.post(f'/chat/message/{message_id}/edit', json={'content': 'x' * 10001})
        self.assertEqual(response.status_code, 400)


if __name__ == '__main__':
    unittest.main()

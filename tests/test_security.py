"""Регрессии безопасности: CSRF, админ-бутстрап, лимиты входа, баны,
приватность существующих чатов (аудит пп. 3, 4, 6, 31, 32)."""
import re
import unittest
from unittest.mock import patch

from models import Ban, Character, Chat, Message, User, db
from services.rate_limit import login_limiter
from tests.base import AppTestCase


class AdminBootstrapTests(AppTestCase):
    def test_registration_does_not_grant_admin(self):
        response = self.client.post('/auth/register', data={
            'username': 'dimasbotyara', 'password': 'password123'})
        self.assertEqual(response.status_code, 302)
        with self.app.app_context():
            user = User.query.filter_by(username='dimasbotyara').one()
            self.assertFalse(user.is_admin)

    def test_make_admin_cli(self):
        self.make_user('alice')
        runner = self.app.test_cli_runner()
        result = runner.invoke(args=['make-admin', 'alice'])
        self.assertEqual(result.exit_code, 0)
        with self.app.app_context():
            self.assertTrue(User.query.filter_by(username='alice').one().is_admin)
        result = runner.invoke(args=['revoke-admin', 'alice'])
        self.assertEqual(result.exit_code, 0)
        with self.app.app_context():
            self.assertFalse(User.query.filter_by(username='alice').one().is_admin)

    def test_make_admin_unknown_user_fails(self):
        result = self.app.test_cli_runner().invoke(args=['make-admin', 'ghost'])
        self.assertNotEqual(result.exit_code, 0)


class PasswordPolicyTests(AppTestCase):
    def test_short_password_rejected(self):
        response = self.client.post('/auth/register', data={
            'username': 'shorty', 'password': '1234'})
        self.assertEqual(response.status_code, 200)
        with self.app.app_context():
            self.assertIsNone(User.query.filter_by(username='shorty').first())

    def test_logout_requires_post(self):
        self.make_user('alice')
        self.login('alice')
        self.assertEqual(self.client.get('/auth/logout').status_code, 405)
        self.assertEqual(self.client.post('/auth/logout').status_code, 302)


class LoginRateLimitTests(AppTestCase):
    def setUp(self):
        super().setUp()
        self.app.config['LOGIN_ATTEMPT_LIMIT'] = 3
        self.app.config['LOGIN_ATTEMPT_WINDOW'] = 60
        login_limiter.reset('127.0.0.1|alice')

    def test_bruteforce_is_limited(self):
        self.make_user('alice')
        for _ in range(3):
            response = self.login('alice', 'wrong-password')
            self.assertEqual(response.status_code, 200)
        response = self.login('alice', 'wrong-password')
        self.assertEqual(response.status_code, 429)
        self.assertIn('Retry-After', response.headers)
        # Даже верный пароль временно не пускает
        self.assertEqual(self.login('alice', 'password123').status_code, 429)
        login_limiter.reset('127.0.0.1|alice')
        self.assertEqual(self.login('alice', 'password123').status_code, 302)


class CsrfTests(AppTestCase):
    CSRF_ENABLED = True

    def csrf_token(self):
        html = self.client.get('/auth/login', follow_redirects=True).get_data(as_text=True)
        match = re.search(r'name="csrf-token" content="([^"]+)"', html)
        self.assertIsNotNone(match, 'csrf meta tag must exist')
        return match.group(1)

    def test_json_post_without_token_rejected(self):
        self.make_user('alice')
        self.login_with_csrf('alice')
        response = self.client.post('/settings/update', json={
            'field': 'display_name', 'value': 'hacked'})
        self.assertEqual(response.status_code, 400)

    def test_json_post_with_header_token_accepted(self):
        self.make_user('alice')
        token = self.login_with_csrf('alice')
        response = self.client.post('/settings/update',
                                    json={'field': 'display_name', 'value': 'Alice'},
                                    headers={'X-CSRFToken': token})
        self.assertEqual(response.status_code, 200)
        with self.app.app_context():
            self.assertEqual(User.query.filter_by(username='alice').one().display_name, 'Alice')

    def login_with_csrf(self, username):
        token = self.csrf_token()
        response = self.client.post('/auth/login', data={
            'username': username, 'password': 'password123', 'csrf_token': token})
        self.assertEqual(response.status_code, 302)
        return self.csrf_token()

    def test_chat_send_requires_csrf(self):
        uid = self.make_user('alice')
        cid = self.make_character(uid)
        chat_id = self.make_chat(uid, cid)
        token = self.login_with_csrf('alice')
        response = self.client.post(f'/chat/send/{chat_id}', json={'message': 'hi'})
        self.assertEqual(response.status_code, 400)
        response = self.client.post(f'/chat/send/{chat_id}', json={'message': 'hi'},
                                    headers={'X-CSRFToken': token})
        self.assertEqual(response.status_code, 200)


class BanPolicyTests(AppTestCase):
    def setUp(self):
        super().setUp()
        self.uid = self.make_user('alice')
        self.cid = self.make_character(self.uid)
        self.chat_id = self.make_chat(self.uid, self.cid)
        self.msg_id = self.add_message(self.chat_id, 'user', 'hello')
        self.login('alice')
        with self.app.app_context():
            db.session.add(Ban(user_id=self.uid, is_permanent=True))
            db.session.commit()

    def test_banned_user_cannot_mutate_content(self):
        self.assertEqual(self.client.post(f'/chat/create/{self.cid}').status_code, 403)
        self.assertEqual(self.client.post(f'/chat/send/{self.chat_id}', json={'message': 'x'}).status_code, 403)
        self.assertEqual(self.client.post(f'/chat/message/{self.msg_id}/edit', json={'content': 'x'}).status_code, 403)
        self.assertEqual(self.client.post(f'/chat/message/{self.msg_id}/delete').status_code, 403)
        self.assertEqual(self.client.post(f'/chat/delete/{self.chat_id}').status_code, 403)
        self.assertEqual(self.client.post(f'/character/delete/{self.cid}').status_code, 403)
        self.assertEqual(self.client.get('/character/create').status_code, 403)


class ExistingChatPrivacyTests(AppTestCase):
    """Персонаж стал приватным — старые чужие чаты закрываются (п. 3)."""

    def setUp(self):
        super().setUp()
        self.alice = self.make_user('alice')
        self.bob = self.make_user('bob')
        self.cid = self.make_character(self.bob, name='Shared')
        self.chat_id = self.make_chat(self.alice, self.cid)
        self.msg_id = self.add_message(self.chat_id, 'user', 'secret hello')
        self.set_model()
        self.login('alice')
        with self.app.app_context():
            db.session.get(Character, self.cid).is_private = True
            db.session.commit()

    def test_send_blocked(self):
        response = self.client.post(f'/chat/send/{self.chat_id}', json={'message': 'x'})
        self.assertEqual(response.status_code, 403)

    def test_generate_blocked(self):
        response = self.client.get(f'/chat/generate/{self.chat_id}')
        self.assertIn('Нет доступа', response.get_data(as_text=True))

    def test_messages_blocked(self):
        self.assertEqual(self.client.get(f'/chat/messages/{self.chat_id}').status_code, 403)

    def test_message_edit_blocked(self):
        self.assertEqual(self.client.post(f'/chat/message/{self.msg_id}/edit',
                                          json={'content': 'x'}).status_code, 403)

    def test_page_redirects(self):
        response = self.client.get(f'/chat/character/{self.cid}')
        self.assertEqual(response.status_code, 302)

    def test_owner_still_has_access(self):
        self.client.post('/auth/logout')
        self.login('bob')
        with self.app.app_context():
            chat = Chat(user_id=self.bob, character_id=self.cid, title='own')
            db.session.add(chat)
            db.session.commit()
            own_chat_id = chat.id
        self.assertEqual(self.client.get(f'/chat/messages/{own_chat_id}').status_code, 200)


class HealthzTests(AppTestCase):
    def test_healthz_is_liveness_only(self):
        with patch('models.db.session.execute', side_effect=RuntimeError('database down')):
            response = self.client.get('/healthz')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json['status'], 'ok')

    def test_readyz_reports_database_and_queue(self):
        response = self.client.get('/readyz')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json, {
            'status': 'ok',
            'checks': {'database': 'ok', 'queue': 'ok', 'lm_studio': 'skipped'},
        })

    def test_readyz_returns_503_when_database_is_unavailable(self):
        with patch('models.db.session.execute', side_effect=RuntimeError('database down')):
            response = self.client.get('/readyz')
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json['checks']['database'], 'error')

    def test_readyz_returns_503_when_queue_is_unavailable(self):
        with patch('services.queue_service.generation_queue.queue_size',
                   side_effect=RuntimeError('queue down')):
            response = self.client.get('/readyz')
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json['checks']['queue'], 'error')

    def test_readyz_optionally_checks_lm_studio(self):
        self.app.config['READINESS_CHECK_LM_STUDIO'] = True

        class ResponseStub:
            status_code = 200

        with patch('app.http_requests.get', return_value=ResponseStub()) as probe:
            response = self.client.get('/readyz')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json['checks']['lm_studio'], 'ok')
        self.assertEqual(probe.call_args.kwargs['timeout'], (1.0, 1.0))

    def test_readyz_reports_unavailable_lm_studio(self):
        self.app.config['READINESS_CHECK_LM_STUDIO'] = True
        with patch('app.http_requests.get', side_effect=TimeoutError()):
            response = self.client.get('/readyz')
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json['checks']['lm_studio'], 'error')


if __name__ == '__main__':
    unittest.main()

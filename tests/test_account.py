"""Экспорт и удаление данных пользователя (PLAN.md, пункт 4).

Проверяем: состав выгрузки (что входит и что не входит), подтверждение
удаления паролем и логином, лимит попыток, запрет удаления администратора
и правила владения: чужие чаты и персонажи не теряются.
"""
import io
import json
import os
import unittest
import zipfile
from datetime import timedelta

from models import ActivityLog, Ban, Character, Chat, Message, User, db
from services.account_service import EXPORT_FORMAT, TOMBSTONE_PREFIX
from services.rate_limit import login_limiter
from services.timeutils import utcnow
from tests.base import AppTestCase

PASSWORD = 'password123'


class AccountTestCase(AppTestCase):
    def setUp(self):
        super().setUp()
        # Лимитер процессный, а id пользователей в каждом тесте начинаются с 1.
        with login_limiter._lock:
            login_limiter._hits.clear()

    def write_avatar(self, filename, payload=b'fake-png-bytes'):
        folder = self.app.config['UPLOAD_FOLDER']
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, filename), 'wb') as f:
            f.write(payload)
        return os.path.join(folder, filename)

    def add_raw_message(self, chat_id, role, content, **kwargs):
        with self.app.app_context():
            msg = Message(chat_id=chat_id, role=role, content=content, **kwargs)
            db.session.add(msg)
            db.session.commit()
            return msg.id

    def export_zip(self):
        response = self.client.get('/account/export')
        self.assertEqual(response.status_code, 200)
        self.addCleanup(response.close)
        return response, zipfile.ZipFile(io.BytesIO(response.data))

    def delete(self, password=PASSWORD, confirm=None):
        return self.client.post('/account/delete', json={
            'password': password,
            'confirm_username': confirm,
        })


class AccountExportTests(AccountTestCase):
    def setUp(self):
        super().setUp()
        self.alice_id = self.make_user('alice')
        self.bob_id = self.make_user('bob')
        self.write_avatar('own-avatar.png', b'ALICE-AVATAR')
        self.write_avatar('bob-avatar.png', b'BOB-AVATAR')

        with self.app.app_context():
            alice = db.session.get(User, self.alice_id)
            alice.personalization = 'люблю длинные ответы'
            alice.display_name = 'Алиса'
            alice.last_ip = '203.0.113.7'
            db.session.commit()

        self.alice_char = self.make_character_with_avatar(
            self.alice_id, 'Алиса-бот', 'own-avatar.png', behavior='ALICE_BEHAVIOR')
        self.bob_char = self.make_character_with_avatar(
            self.bob_id, 'Боб-бот', 'bob-avatar.png', behavior='BOB_SECRET_BEHAVIOR')

        # Чат Алисы со своим персонажем, с вариантом ответа.
        self.own_chat = self.make_chat(self.alice_id, self.alice_char, title='Свой чат')
        self.add_raw_message(self.own_chat, 'user', 'привет')
        main = self.add_raw_message(self.own_chat, 'assistant', 'ответ основной')
        self.add_raw_message(self.own_chat, 'assistant', 'ответ-вариант', variant_of=main, rating=1)

        # Чат Алисы с чужим персонажем Боба.
        self.alice_with_bob = self.make_chat(self.alice_id, self.bob_char, title='У Боба')
        self.add_raw_message(self.alice_with_bob, 'user', 'мой вопрос Бобу')

        # Чат Боба с персонажем Алисы: его сообщения Алисе не принадлежат.
        self.bob_with_alice = self.make_chat(self.bob_id, self.alice_char, title='Чужой чат')
        self.add_raw_message(self.bob_with_alice, 'user', 'BOB_PRIVATE_MESSAGE')

    def make_character_with_avatar(self, creator_id, name, avatar, behavior=''):
        with self.app.app_context():
            char = Character(name=name, creator_id=creator_id, avatar_filename=avatar,
                             behavior=behavior, first_message='Привет!')
            db.session.add(char)
            db.session.commit()
            return char.id

    def test_export_requires_login(self):
        response = self.client.get('/account/export')
        self.assertEqual(response.status_code, 302)
        self.assertIn('/auth/login', response.headers['Location'])

    def test_export_is_zip_attachment_with_own_data(self):
        self.login('alice')
        response, archive = self.export_zip()
        self.assertIn('attachment', response.headers['Content-Disposition'])
        self.assertIn('botyararp-export-', response.headers['Content-Disposition'])
        self.assertTrue(response.headers['Content-Disposition'].endswith('.zip'))
        self.assertEqual(response.headers['Cache-Control'], 'no-store')

        names = set(archive.namelist())
        self.assertIn('account.json', names)
        self.assertIn('avatars/own-avatar.png', names)
        self.assertNotIn('avatars/bob-avatar.png', names)

        document = json.loads(archive.read('account.json'))
        self.assertEqual(document['format'], EXPORT_FORMAT)
        self.assertEqual(document['version'], 1)
        self.assertEqual(document['profile']['username'], 'alice')
        self.assertEqual(document['profile']['display_name'], 'Алиса')
        self.assertEqual(document['profile']['personalization'], 'люблю длинные ответы')

    def test_export_excludes_secrets_and_service_fields(self):
        self.login('alice')
        _, archive = self.export_zip()
        raw = archive.read('account.json').decode('utf-8')
        document = json.loads(raw)
        # Пароль, IP, права и счётчики токенов не попадают в выгрузку.
        for forbidden in ('password_hash', 'last_ip', 'is_admin', 'tokens_used_this_hour',
                          'token_limit_per_hour', '203.0.113.7'):
            self.assertNotIn(forbidden, raw)
        self.assertNotIn('pbkdf2', raw)
        self.assertNotIn('scrypt', raw)
        self.assertEqual(set(document['profile']),
                         {'username', 'display_name', 'show_name_to_ai', 'personalization',
                          'accent_color', 'theme', 'language', 'created_at'})

    def test_export_contains_own_characters_and_chats_only(self):
        self.login('alice')
        _, archive = self.export_zip()
        raw = archive.read('account.json').decode('utf-8')
        document = json.loads(raw)

        self.assertEqual([c['name'] for c in document['characters']], ['Алиса-бот'])
        self.assertEqual(document['characters'][0]['behavior'], 'ALICE_BEHAVIOR')
        self.assertEqual(document['characters'][0]['avatar'], 'avatars/own-avatar.png')

        titles = sorted(c['title'] for c in document['chats'])
        self.assertEqual(titles, ['Свой чат', 'У Боба'])
        # Чужая карточка и чужие сообщения не выгружаются.
        self.assertNotIn('BOB_SECRET_BEHAVIOR', raw)
        self.assertNotIn('BOB_PRIVATE_MESSAGE', raw)
        self.assertNotIn('avatars/bob-avatar.png', archive.namelist())

        own = next(c for c in document['chats'] if c['title'] == 'Свой чат')
        self.assertTrue(own['character']['is_own'])
        self.assertIsNone(own['character']['creator'])
        # Вариант ссылается на индекс основного сообщения в этом же чате.
        self.assertEqual([m['role'] for m in own['messages']], ['user', 'assistant', 'assistant'])
        self.assertEqual(own['messages'][2]['variant_of'], 1)
        self.assertEqual(own['messages'][2]['rating'], 1)

        foreign = next(c for c in document['chats'] if c['title'] == 'У Боба')
        self.assertFalse(foreign['character']['is_own'])
        self.assertEqual(foreign['character']['creator'], 'bob')
        self.assertEqual(foreign['character']['name'], 'Боб-бот')

    def test_export_hides_name_of_foreign_private_character(self):
        with self.app.app_context():
            char = db.session.get(Character, self.bob_char)
            char.is_private = True
            db.session.commit()
        self.login('alice')
        _, archive = self.export_zip()
        raw = archive.read('account.json').decode('utf-8')
        foreign = next(c for c in json.loads(raw)['chats'] if c['title'] == 'У Боба')
        self.assertIsNone(foreign['character']['name'])
        self.assertIsNone(foreign['character']['creator'])
        self.assertNotIn('Боб-бот', raw)

    def test_export_is_blocked_for_banned_session(self):
        self.login('alice')
        with self.app.app_context():
            db.session.add(Ban(user_id=self.alice_id, is_permanent=True, reason='test'))
            db.session.commit()
        response = self.client.get('/account/export')
        self.assertEqual(response.status_code, 403)


class AccountDeleteValidationTests(AccountTestCase):
    def setUp(self):
        super().setUp()
        self.alice_id = self.make_user('alice')
        self.login('alice')

    def test_rejects_wrong_username_confirmation(self):
        response = self.delete(confirm='alice-x')
        self.assertEqual(response.status_code, 400)
        self.assertIn('error', response.get_json())
        self.assertTrue(self.user_exists('alice'))

    def test_username_confirmation_is_case_insensitive(self):
        response = self.delete(confirm='  ALICE ')
        self.assertEqual(response.status_code, 200)
        self.assertFalse(self.user_exists('alice'))

    def test_rejects_wrong_password(self):
        response = self.delete(password='wrong-password', confirm='alice')
        self.assertEqual(response.status_code, 403)
        self.assertTrue(self.user_exists('alice'))

    def test_rate_limits_repeated_wrong_passwords(self):
        self.app.config.update(LOGIN_ATTEMPT_LIMIT=2, LOGIN_ATTEMPT_WINDOW=600)
        self.assertEqual(self.delete(password='bad', confirm='alice').status_code, 403)
        self.assertEqual(self.delete(password='bad', confirm='alice').status_code, 403)
        limited = self.delete(password=PASSWORD, confirm='alice')
        self.assertEqual(limited.status_code, 429)
        self.assertIn('Retry-After', limited.headers)
        self.assertTrue(self.user_exists('alice'))

    def test_requires_login(self):
        self.client.post('/auth/logout')
        response = self.delete(confirm='alice')
        self.assertEqual(response.status_code, 302)
        self.assertTrue(self.user_exists('alice'))

    def test_admin_cannot_delete_own_account(self):
        self.make_user('root', is_admin=True)
        self.client.post('/auth/logout')
        self.login('root')
        response = self.delete(confirm='root')
        self.assertEqual(response.status_code, 403)
        self.assertTrue(self.user_exists('root'))

    def user_exists(self, username):
        with self.app.app_context():
            return User.query.filter_by(username=username).first() is not None


class AccountDeleteOwnershipTests(AccountTestCase):
    """Правила владения: что удаляется, что переходит, что остаётся."""

    def setUp(self):
        super().setUp()
        self.alice_id = self.make_user('alice')
        self.bob_id = self.make_user('bob')
        self.carol_id = self.make_user('carol')
        self.write_avatar('alone.png', b'ALONE')
        self.write_avatar('shared.png', b'SHARED')

        # Персонаж Алисы без чужих чатов: удаляется вместе с аватаром.
        self.alone_char = self.make_character_with_avatar(self.alice_id, 'Одиночка', 'alone.png')
        self.alone_chat = self.make_chat(self.alice_id, self.alone_char)
        self.add_raw_message(self.alone_chat, 'user', 'мой чат с одиночкой')

        # Персонаж Алисы, с которым общается Карол: переходит служебной записи.
        self.shared_char = self.make_character_with_avatar(self.alice_id, 'Общий', 'shared.png')
        self.own_shared_chat = self.make_chat(self.alice_id, self.shared_char)
        self.add_raw_message(self.own_shared_chat, 'user', 'свой чат с общим')
        self.carol_chat = self.make_chat(self.carol_id, self.shared_char, title='Карол')
        self.add_raw_message(self.carol_chat, 'user', 'КАРОЛ_СООБЩЕНИЕ')
        self.add_raw_message(self.carol_chat, 'assistant', 'ответ Карол')

        # Чат Алисы с персонажем Боба: удаляется вместе с сообщениями.
        self.bob_char = self.make_character_with_avatar(self.bob_id, 'Бобовый', None)
        self.alice_bob_chat = self.make_chat(self.alice_id, self.bob_char)
        self.add_raw_message(self.alice_bob_chat, 'user', 'мой чат у Боба')

        # Ban, ссылавшийся на Алису (истёкший), и журнал с её действиями.
        with self.app.app_context():
            ban = Ban(user_id=self.alice_id, is_permanent=False,
                      expires_at=utcnow() - timedelta(days=1), reason='истёк')
            db.session.add(ban)
            db.session.add(ActivityLog(level='info', category='chat', message='действие',
                                       user_id=self.alice_id))
            db.session.commit()
            self.ban_id = ban.id

        self.login('alice')

    def make_character_with_avatar(self, creator_id, name, avatar):
        with self.app.app_context():
            char = Character(name=name, creator_id=creator_id, avatar_filename=avatar or '')
            db.session.add(char)
            db.session.commit()
            return char.id

    def delete_alice(self):
        response = self.delete(confirm='alice')
        self.assertEqual(response.status_code, 200, response.get_json())
        body = response.get_json()
        self.assertTrue(body['success'])
        self.assertEqual(body['redirect'], '/auth/login')
        return body

    def test_full_deletion_follows_ownership_rules(self):
        alone_avatar = os.path.join(self.app.config['UPLOAD_FOLDER'], 'alone.png')
        shared_avatar = os.path.join(self.app.config['UPLOAD_FOLDER'], 'shared.png')
        self.delete_alice()

        with self.app.app_context():
            self.assertIsNone(User.query.filter_by(username='alice').first())

            # Одиночка и его чат удалены, файл аватара убран.
            self.assertIsNone(db.session.get(Character, self.alone_char))
            self.assertIsNone(db.session.get(Chat, self.alone_chat))
            self.assertFalse(os.path.exists(alone_avatar))

            # Чат Алисы с Бобом удалён, персонаж Боба и его создатель на месте.
            self.assertIsNone(db.session.get(Chat, self.alice_bob_chat))
            bob_char = db.session.get(Character, self.bob_char)
            self.assertEqual(bob_char.creator_id, self.bob_id)

            # Общий персонаж остался, у Карол — её чат и сообщения целы.
            shared = db.session.get(Character, self.shared_char)
            self.assertIsNotNone(shared)
            tombstone = db.session.get(User, shared.creator_id)
            self.assertTrue(tombstone.username.startswith(TOMBSTONE_PREFIX))
            self.assertFalse(tombstone.is_admin)
            self.assertIsNone(db.session.get(Chat, self.own_shared_chat))
            carol_chat = db.session.get(Chat, self.carol_chat)
            self.assertEqual(carol_chat.user_id, self.carol_id)
            contents = [m.content for m in Message.query.filter_by(chat_id=self.carol_chat)]
            self.assertIn('КАРОЛ_СООБЩЕНИЕ', contents)
            self.assertTrue(os.path.exists(shared_avatar))

            # Своих сообщений Алисы в БД не осталось.
            self.assertEqual(Message.query.filter_by(chat_id=self.alone_chat).count(), 0)
            self.assertEqual(Message.query.filter(Message.content.in_(
                ['свой чат с общим', 'мой чат у Боба', 'мой чат с одиночкой'])).count(), 0)

            # Ссылки на пользователя обезличены, сами записи сохранены.
            self.assertIsNone(db.session.get(Ban, self.ban_id).user_id)
            log = ActivityLog.query.filter_by(message='действие').one()
            self.assertIsNone(log.user_id)

    def test_tombstone_account_cannot_log_in(self):
        self.delete_alice()
        with self.app.app_context():
            shared = db.session.get(Character, self.shared_char)
            username = db.session.get(User, shared.creator_id).username
        self.client.post('/auth/logout')
        # Пароль случайный и нигде не выдаётся: вход не проходит ни с каким паролем.
        response = self.login(username, password='anything-at-all')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get('/account/export').status_code, 302)

    def test_session_is_logged_out_after_deletion(self):
        self.delete_alice()
        response = self.client.get('/account/export')
        self.assertEqual(response.status_code, 302)
        self.assertIn('/auth/login', response.headers['Location'])

    def test_deleted_user_password_no_longer_works(self):
        self.delete_alice()
        self.client.post('/auth/logout')
        response = self.login('alice')
        self.assertEqual(response.status_code, 200)
        with self.app.app_context():
            self.assertIsNone(User.query.filter_by(username='alice').first())

    def test_no_orphan_rows_remain(self):
        self.delete_alice()
        with self.app.app_context():
            alice_ids = [self.alice_id]
            self.assertEqual(Chat.query.filter(Chat.user_id.in_(alice_ids)).count(), 0)
            self.assertEqual(Character.query.filter(Character.creator_id.in_(alice_ids)).count(), 0)
            # Все оставшиеся чаты ссылаются на существующих пользователей и персонажей.
            for chat in Chat.query.all():
                self.assertIsNotNone(db.session.get(User, chat.user_id))
                self.assertIsNotNone(db.session.get(Character, chat.character_id))
            for char in Character.query.all():
                self.assertIsNotNone(db.session.get(User, char.creator_id))


if __name__ == '__main__':
    unittest.main()

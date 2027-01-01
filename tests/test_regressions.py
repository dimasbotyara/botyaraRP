"""Регрессии по итогам разбора кода: удаление базы вариантов ответа,
старая база без alembic_version, мусорный JSON в теле запроса, CSRF в
форме бэкапа, карточка с не-словарными extensions, иконка кнопки
отправки/остановки в чате."""
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from models import Character, Message, SiteSettings, User, db
from services.character_card import parse_character_card
from services.chat_history import detach_variant_children
from tests.base import AppTestCase

ROOT = Path(__file__).resolve().parents[1]


class VariantDeletionTests(AppTestCase):
    """Удаление основного варианта (базы) больше не падает с 500."""

    def setUp(self):
        super().setUp()
        self.uid = self.make_user('alice')
        self.cid = self.make_character(self.uid)
        self.chat_id = self.make_chat(self.uid, self.cid)
        self.login('alice')
        with self.app.app_context():
            db.session.add(Message(chat_id=self.chat_id, role='user', content='привет'))
            base = Message(chat_id=self.chat_id, role='assistant', content='ответ 1')
            db.session.add(base)
            db.session.flush()
            first_variant = Message(chat_id=self.chat_id, role='assistant',
                                    content='ответ 2', variant_of=base.id)
            second_variant = Message(chat_id=self.chat_id, role='assistant',
                                     content='ответ 3', variant_of=base.id)
            db.session.add_all([first_variant, second_variant])
            db.session.commit()
            self.base_id = base.id
            self.first_id = first_variant.id
            self.second_id = second_variant.id

    def test_delete_variant_base_promotes_latest_variant(self):
        response = self.client.post(f'/chat/message/{self.base_id}/delete')
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json()['success'])
        with self.app.app_context():
            self.assertIsNone(db.session.get(Message, self.base_id))
            promoted = db.session.get(Message, self.second_id)
            self.assertIsNone(promoted.variant_of)
            sibling = db.session.get(Message, self.first_id)
            self.assertEqual(sibling.variant_of, self.second_id)

    def test_chat_page_and_context_survive_variant_base_deletion(self):
        self.client.post(f'/chat/message/{self.base_id}/delete')
        with self.app.app_context():
            self.assertEqual(Message.query.filter_by(chat_id=self.chat_id).count(), 3)
        page = self.client.get(f'/chat/character/{self.cid}?chat_id={self.chat_id}')
        self.assertEqual(page.status_code, 200)
        self.assertIn('ответ 3', page.get_data(as_text=True))
        self.assertEqual(self.client.get(f'/chat/context/{self.chat_id}').status_code, 200)

    def test_delete_single_variant_leaves_base_untouched(self):
        response = self.client.post(f'/chat/message/{self.first_id}/delete')
        self.assertEqual(response.status_code, 200)
        with self.app.app_context():
            base = db.session.get(Message, self.base_id)
            self.assertIsNotNone(base)
            self.assertIsNone(base.variant_of)

    def test_detach_helper_is_noop_without_children(self):
        with self.app.app_context():
            # У варианта второго уровня детей нет — трогать нечего.
            variant = db.session.get(Message, self.second_id)
            self.assertIsNone(detach_variant_children(variant))
            db.session.commit()
            self.assertEqual(db.session.get(Message, self.second_id).variant_of, self.base_id)

    def test_swipe_still_works_after_variant_base_deletion(self):
        self.client.post(f'/chat/message/{self.base_id}/delete')
        # После удаления базы в группе остались два варианта: активный
        # (последний) и его «сиблинг» — свайпы должны листаться дальше.
        response = self.client.post(f'/chat/message/{self.first_id}/variant')
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        payload = response.get_json()
        self.assertEqual(payload['variant']['count'], 2)
        self.assertEqual(payload['variant']['base_id'], self.second_id)
        self.assertEqual(payload['variant']['index'], 1)
        html = self.client.get(f'/chat/character/{self.cid}?chat_id={self.chat_id}').get_data(as_text=True)
        self.assertIn('variant-switcher', html)


class LegacyDatabaseAdoptionTests(unittest.TestCase):
    """Старая база без alembic_version поднимается до актуальной схемы.

    Раньше ensure_schema() знал только про жёсткий список колонок и
    пропускал temperature/top_p/variant_of/prompt_tokens, после чего
    create_app() падал на первом же запросе SiteSettings с
    «no such column: site_settings.temperature».
    """

    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        self.db_path = os.path.join(self.tempdir.name, 'old.db')
        self._build_legacy_database(self.db_path)

    @staticmethod
    def _build_legacy_database(path):
        conn = sqlite3.connect(path)
        conn.executescript('''
            CREATE TABLE site_settings (id INTEGER PRIMARY KEY, site_name VARCHAR(200),
                lm_studio_host VARCHAR(200), lm_studio_port INTEGER, rp_model VARCHAR(200),
                vision_model VARCHAR(200), vision_enabled BOOLEAN,
                global_system_prompt TEXT, default_token_limit INTEGER);
            CREATE TABLE users (id INTEGER PRIMARY KEY, username VARCHAR(80) NOT NULL UNIQUE,
                password_hash VARCHAR(256) NOT NULL, display_name VARCHAR(80),
                show_name_to_ai BOOLEAN, personalization TEXT, accent_color VARCHAR(30),
                theme VARCHAR(10), token_limit_per_hour INTEGER, tokens_used_this_hour INTEGER,
                token_usage_reset_at DATETIME, last_ip VARCHAR(45), is_admin BOOLEAN,
                created_at DATETIME);
            CREATE TABLE characters (id INTEGER PRIMARY KEY, name VARCHAR(100) NOT NULL,
                avatar_filename VARCHAR(256), first_message TEXT, behavior TEXT,
                appearance TEXT, is_private BOOLEAN, creator_id INTEGER NOT NULL,
                created_at DATETIME);
            CREATE TABLE chats (id INTEGER PRIMARY KEY, title VARCHAR(200),
                user_id INTEGER NOT NULL, character_id INTEGER NOT NULL,
                created_at DATETIME, updated_at DATETIME);
            CREATE TABLE messages (id INTEGER PRIMARY KEY, chat_id INTEGER NOT NULL,
                role VARCHAR(20) NOT NULL, content TEXT NOT NULL, rating INTEGER,
                is_cancelled BOOLEAN, created_at DATETIME);
            CREATE TABLE bans (id INTEGER PRIMARY KEY, user_id INTEGER, banned_ip VARCHAR(45),
                reason VARCHAR(500), is_permanent BOOLEAN, expires_at DATETIME,
                created_at DATETIME, banned_by INTEGER);
            CREATE TABLE activity_logs (id INTEGER PRIMARY KEY, level VARCHAR(10),
                category VARCHAR(50), message TEXT NOT NULL, user_id INTEGER,
                ip_address VARCHAR(45), created_at DATETIME);
            INSERT INTO site_settings (id, site_name) VALUES (1, 'AI Roleplay');
            INSERT INTO users (username, password_hash, is_admin)
                VALUES ('old', 'x', 1);
        ''')
        conn.commit()
        conn.close()

    def test_create_app_adds_all_missing_columns_and_indexes(self):
        from app import create_app
        from config import Config
        uri = 'sqlite:///' + self.db_path
        with patch.object(Config, 'SQLALCHEMY_DATABASE_URI', uri), \
             patch.object(Config, 'UPLOAD_FOLDER', self.tempdir.name + '/uploads'), \
             patch.object(Config, 'LEGACY_UPLOAD_FOLDER', self.tempdir.name + '/legacy'), \
             patch.object(Config, 'ADMINS_FILE', self.tempdir.name + '/admins.txt'), \
             patch.object(Config, 'ADMINS_FILE_WATCH', False):
            app = create_app()
            with app.app_context():
                settings = SiteSettings.get_settings()
                self.assertEqual(settings.site_name, 'AI Roleplay')
                # Колонки из миграций этапа 5 появились и читаются моделью.
                self.assertIsNotNone(settings.temperature)
                self.assertEqual(Message.query.count(), 0)
                db.session.remove()
        conn = sqlite3.connect(self.db_path)
        try:
            message_columns = {row[1] for row in conn.execute('PRAGMA table_info(messages)')}
            settings_columns = {row[1] for row in conn.execute('PRAGMA table_info(site_settings)')}
            indexes = {row[0] for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='index' AND name LIKE 'ix_%'")}
            version = conn.execute('SELECT version_num FROM alembic_version').fetchone()[0]
        finally:
            conn.close()
        self.assertTrue({'variant_of', 'prompt_tokens', 'completion_tokens',
                         'is_greeting'} <= message_columns)
        self.assertTrue({'temperature', 'top_p', 'context_size',
                         'max_response_tokens'} <= settings_columns)
        self.assertIn('ix_messages_variant_of', indexes)
        self.assertIn('ix_messages_chat_created', indexes)
        self.assertTrue(version)


class JsonPayloadRobustnessTests(AppTestCase):
    """Не-словарное JSON-тело даёт 4xx, а не 500."""

    def setUp(self):
        super().setUp()
        self.uid = self.make_user('alice', is_admin=True)
        self.cid = self.make_character(self.uid)
        self.chat_id = self.make_chat(self.uid, self.cid)
        self.msg_id = self.add_message(self.chat_id, 'assistant', 'hi')
        self.login('alice')

    BAD_BODIES = ('[1, 2]', '"string"', '123', 'null')

    def _statuses(self, url):
        return {body: self.client.post(url, data=body, content_type='application/json').status_code
                for body in self.BAD_BODIES}

    def test_settings_update_rejects_unhashable_field(self):
        for body, status in self._statuses('/settings/update').items():
            self.assertEqual(status, 400, body)

    def test_chat_endpoints_tolerate_bad_json(self):
        for url in (f'/chat/rename/{self.chat_id}', f'/chat/send/{self.chat_id}',
                    f'/chat/message/{self.msg_id}/rate', f'/chat/message/{self.msg_id}/edit'):
            for body, status in self._statuses(url).items():
                self.assertLess(status, 500, f'{url} {body}')

    def test_admin_endpoints_tolerate_bad_json(self):
        for url in (f'/admin/user/{self.uid}/token_limit', f'/admin/user/{self.uid}/admin',
                    '/admin/ban'):
            for body, status in self._statuses(url).items():
                self.assertLess(status, 500, f'{url} {body}')

    def test_account_delete_non_string_fields_do_not_crash(self):
        self.make_user('bob')
        self.login('bob')
        for payload in ({'password': 123, 'confirm_username': 'bob'},
                        {'password': 'password123', 'confirm_username': 5},
                        {'password': ['a'], 'confirm_username': ['bob']}):
            response = self.client.post('/account/delete', json=payload)
            self.assertLess(response.status_code, 500, payload)

    def test_ban_rejects_non_string_duration(self):
        target = self.make_user('bob')
        response = self.client.post('/admin/ban', json={'username': 'bob', 'duration': []})
        self.assertLess(response.status_code, 500)
        with self.app.app_context():
            self.assertIsNotNone(db.session.get(User, target))

    def test_token_limit_rejects_overflowing_value(self):
        target = self.make_user('bob')
        with self.app.app_context():
            before = db.session.get(User, target).token_limit_per_hour
        response = self.client.post(
            f'/admin/user/{target}/token_limit',
            data='{"token_limit": 99999999999999999999999}',
            content_type='application/json')
        self.assertEqual(response.status_code, 400)
        with self.app.app_context():
            self.assertEqual(db.session.get(User, target).token_limit_per_hour, before)

    def test_token_limit_accepts_bounded_value(self):
        target = self.make_user('bob')
        response = self.client.post(f'/admin/user/{target}/token_limit',
                                    json={'token_limit': 1000})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()['new_limit'], 1000)


class OversizedIntegerIdTests(AppTestCase):
    """Целые вне диапазона SQLite (больше 2**63-1) дают 404, а не 500.

    SQLite биндит только знаковые 64-битные числа, поэтому
    /chat/context/99999999999999999999999 падал с OverflowError.
    """

    HUGE = 99999999999999999999999

    def setUp(self):
        super().setUp()
        self.uid = self.make_user('alice', is_admin=True)
        self.cid = self.make_character(self.uid)
        self.chat_id = self.make_chat(self.uid, self.cid)
        self.msg_id = self.add_message(self.chat_id, 'assistant', 'hi')
        self.login('alice')

    def test_path_ids_outside_sqlite_range_return_404(self):
        huge = self.HUGE
        urls = [
            (f'/chat/context/{huge}', 'get'),
            (f'/chat/messages/{huge}', 'get'),
            (f'/chat/generate/{huge}', 'get'),
            (f'/chat/message/{huge}/delete', 'post'),
            (f'/chat/message/{huge}/variant', 'post'),
            (f'/chat/message/{huge}/rate', 'post'),
            (f'/chat/message/{huge}/edit', 'post'),
            (f'/chat/character/{huge}', 'get'),
            (f'/admin/user/{huge}/token_limit', 'post'),
            (f'/character/export/{huge}/tavern.png', 'get'),
            (f'/character/avatar/{huge}', 'get'),
            (f'/admin/unban/{huge}', 'post'),
        ]
        for url, method in urls:
            with self.subTest(url=url):
                response = getattr(self.client, method)(url)
                self.assertEqual(response.status_code, 404, url)

    def test_normal_ids_still_route(self):
        self.assertEqual(self.client.get(f'/chat/context/{self.chat_id}').status_code, 200)
        self.assertEqual(self.client.get(f'/chat/character/{self.cid}').status_code, 200)

    def test_query_ids_outside_sqlite_range_are_ignored(self):
        huge = self.HUGE
        response = self.client.get(f'/chat/character/{self.cid}?chat_id={huge}')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get(f'/admin/logs?page={huge}').status_code, 200)
        self.assertEqual(self.client.get('/admin/logs?page=-5').status_code, 200)
        self.assertEqual(self.client.get('/admin/logs?page=abc').status_code, 200)

    def test_url_for_from_route_still_builds(self):
        from flask import url_for
        with self.app.test_request_context():
            self.assertEqual(url_for('chat.context_usage', chat_id=7), '/chat/context/7')


class CharacterCardRobustnessTests(AppTestCase):
    def test_import_card_tolerates_string_extensions(self):
        raw = b'{"name": "Alien", "data": {"extensions": "not-a-dict"}, "first_mes": "hi"}'
        fields = parse_character_card(raw, 'alien.json')
        self.assertEqual(fields['name'], 'Alien')
        self.assertEqual(fields['first_message'], 'hi')

    def test_import_endpoint_does_not_500_on_string_extensions(self):
        uid = self.make_user('alice')
        self.login('alice')
        import io
        raw = b'{"name": "Alien", "data": {"extensions": "not-a-dict"}}'
        response = self.client.post(
            '/character/import',
            data={'card': (io.BytesIO(raw), 'alien.json')},
            content_type='multipart/form-data',
        )
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        self.assertTrue(response.get_json()['success'])
        with self.app.app_context():
            self.assertIsNotNone(Character.query.filter_by(name='Alien', creator_id=uid).first())


class AdminBackupCsrfTests(AppTestCase):
    """Форма «Скачать бэкап» отправляется POST-ом и обязана нести CSRF-токен."""

    CSRF_ENABLED = True

    def test_backup_form_has_csrf_token_field(self):
        self.make_user('admin', is_admin=True)
        token = re.search(r'name="csrf-token" content="([^"]+)"',
                          self.client.get('/auth/login').get_data(as_text=True)).group(1)
        self.client.post('/auth/login', data={
            'username': 'admin', 'password': 'password123', 'csrf_token': token})
        html = self.client.get('/admin/backup').get_data(as_text=True)
        form = re.search(r'<form method="POST" action="/admin/backup/create".*?</form>', html, re.S)
        self.assertIsNotNone(form, 'ожидалась форма создания бэкапа')
        self.assertIn('name="csrf_token"', form.group(0))

    def test_backup_post_without_csrf_is_rejected_with_400(self):
        self.make_user('admin', is_admin=True)
        token = re.search(r'name="csrf-token" content="([^"]+)"',
                          self.client.get('/auth/login').get_data(as_text=True)).group(1)
        self.client.post('/auth/login', data={
            'username': 'admin', 'password': 'password123', 'csrf_token': token})
        response = self.client.post('/admin/backup/create', data={})
        self.assertEqual(response.status_code, 400)


class ChatSendIconTests(unittest.TestCase):
    """Кнопка отправки/остановки: подстановка ICONS_URL в шаблоне иконки."""

    def _run_node(self, script, *args):
        node = shutil.which('node')
        if not node:
            self.skipTest('node недоступен')
        result = subprocess.run([node, str(script), *args], capture_output=True,
                                text=True, timeout=60)
        self.assertEqual(result.returncode, 0, msg=result.stdout + '\n' + result.stderr)

    def test_update_send_button_builds_real_icon_url(self):
        self._run_node(ROOT / 'tests' / 'test_chat_generation.js')

    def test_icon_template_uses_backticks(self):
        source = (ROOT / 'static' / 'js' / 'chat-generation.js').read_text(encoding='utf-8')
        self.assertNotIn("'<use href=\"${ICONS_URL}", source)
        self.assertIn('`<use href="${ICONS_URL}#stop"></use>`', source)
        self.assertIn('`<use href="${ICONS_URL}#send"></use>`', source)


if __name__ == '__main__':
    unittest.main()

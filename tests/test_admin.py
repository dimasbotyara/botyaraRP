"""Админка и прочие регрессии: страница пользователей, сохранение модели
при недоступной LM Studio, пагинация логов, аватарки, агрегаты,
автообновление схемы (аудит пп. 27, 29, 30, 45, 47, 48)."""
import io
import os
import unittest
from unittest.mock import patch

from PIL import Image
from sqlalchemy import text

from app import ensure_schema
from models import ActivityLog, Character, Chat, Message, SiteSettings, User, character_stats_map, db, user_stats_map
from tests.base import AppTestCase


class AdminPagesTests(AppTestCase):
    def setUp(self):
        super().setUp()
        self.admin = self.make_user('admin', is_admin=True)
        self.login('admin')

    def test_users_page_renders(self):
        response = self.client.get('/admin/users')
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn('admin', html)
        self.assertNotIn('Лимит токенов/час', html)

        self.app.config['TOKEN_LIMIT_ENABLED'] = True
        response = self.client.get('/admin/users')
        self.assertIn('Лимит токенов/час', response.get_data(as_text=True))

    def test_settings_save_without_default_token_limit_when_disabled(self):
        with patch('routes.admin.get_available_models', return_value=[]):
            res = self.client.post('/admin/settings', data={
                'site_name': 'botyaraRP',
                'lm_studio_host': '127.0.0.1',
                'lm_studio_port': '1234',
                'rp_model': '',
                'vision_model': '',
                'global_system_prompt': '',
                'context_size': '12000',
                'max_response_tokens': '1536',
            })
            self.assertEqual(res.status_code, 302)
        with self.app.app_context():
            s = SiteSettings.get_settings()
            self.assertEqual(s.context_size, 12000)
            self.assertEqual(s.max_response_tokens, 1536)

    def test_settings_keep_saved_model_when_lm_studio_down(self):
        with self.app.app_context():
            s = SiteSettings.get_settings()
            s.rp_model = 'saved-model'
            s.vision_model = 'saved-vision'
            db.session.commit()
            SiteSettings.invalidate_cache()

        with patch('routes.admin.get_available_models', return_value=[]):
            response = self.client.get('/admin/settings')
            self.assertEqual(response.status_code, 200)
            html = response.get_data(as_text=True)
            self.assertIn('saved-model', html)
            self.assertIn('сейчас недоступна', html)

            response = self.client.post('/admin/settings', data={
                'site_name': 'New Name',
                'lm_studio_host': '127.0.0.1',
                'lm_studio_port': '1234',
                'rp_model': 'saved-model',
                'vision_model': 'saved-vision',
                'global_system_prompt': '',
                'default_token_limit': '32000',
                'context_size': '8000',
                'max_response_tokens': '2048',
            })
            self.assertEqual(response.status_code, 302)

        with self.app.app_context():
            s = SiteSettings.get_settings()
            self.assertEqual(s.site_name, 'New Name')
            self.assertEqual(s.rp_model, 'saved-model')

    def test_context_settings_saved(self):
        with patch('routes.admin.get_available_models', return_value=[]):
            self.client.post('/admin/settings', data={
                'site_name': 'Site',
                'lm_studio_host': '127.0.0.1',
                'lm_studio_port': '1234',
                'rp_model': '',
                'vision_model': '',
                'global_system_prompt': '',
                'default_token_limit': '32000',
                'context_size': '16000',
                'max_response_tokens': '1024',
            })
        with self.app.app_context():
            s = SiteSettings.get_settings()
            self.assertEqual(s.context_size, 16000)
            self.assertEqual(s.max_response_tokens, 1024)

    def test_logs_pagination_and_search(self):
        with self.app.app_context():
            for i in range(120):
                db.session.add(ActivityLog(message=f'entry {i}', level='info', category='system'))
            db.session.add(ActivityLog(message='unique needle', level='warn', category='auth'))
            db.session.commit()

        response = self.client.get('/admin/logs')
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn('Страница 1 из 3', html)

        response = self.client.get('/admin/logs?page=3')
        self.assertEqual(response.status_code, 200)

        response = self.client.get('/admin/logs?q=needle')
        html = response.get_data(as_text=True)
        self.assertIn('unique needle', html)
        self.assertNotIn('entry 119', html)

        response = self.client.get('/admin/logs?level=warn&category=auth')
        self.assertIn('unique needle', response.get_data(as_text=True))


class AvatarTests(AppTestCase):
    def setUp(self):
        super().setUp()
        self.uid = self.make_user('alice')
        self.login('alice')

    def _png_bytes(self, size=(64, 32)):
        buf = io.BytesIO()
        Image.new('RGB', size, (200, 100, 50)).save(buf, 'PNG')
        buf.seek(0)
        return buf

    def test_valid_avatar_processed_before_save(self):
        response = self.client.post('/character/create', data={
            'name': 'WithAvatar',
            'avatar': (self._png_bytes(), 'avatar.png'),
        }, content_type='multipart/form-data')
        self.assertEqual(response.status_code, 302)
        with self.app.app_context():
            char = Character.query.filter_by(name='WithAvatar').one()
            path = os.path.join(self.app.config['UPLOAD_FOLDER'], char.avatar_filename)
            self.assertTrue(os.path.exists(path))
            with Image.open(path) as img:
                self.assertEqual(img.size, (512, 512))
        # Никаких временных файлов не осталось
        leftovers = [f for f in os.listdir(self.app.config['UPLOAD_FOLDER']) if f.endswith('.tmp')]
        self.assertEqual(leftovers, [])

    def test_fake_image_rejected_and_no_file_left(self):
        response = self.client.post('/character/create', data={
            'name': 'BadAvatar',
            'avatar': (io.BytesIO(b'not an image at all'), 'evil.png'),
        }, content_type='multipart/form-data')
        self.assertEqual(response.status_code, 400)
        with self.app.app_context():
            self.assertEqual(Character.query.filter_by(name='BadAvatar').count(), 0)
        uploads = self.app.config['UPLOAD_FOLDER']
        self.assertEqual(os.listdir(uploads) if os.path.exists(uploads) else [], [])

    def test_oversized_avatar_rejected(self):
        self.app.config['MAX_AVATAR_SIZE'] = 100
        response = self.client.post('/character/create', data={
            'name': 'BigAvatar',
            'avatar': (self._png_bytes((256, 256)), 'big.png'),
        }, content_type='multipart/form-data')
        self.assertEqual(response.status_code, 400)

    def test_edit_keeps_old_avatar_on_bad_upload(self):
        self.client.post('/character/create', data={
            'name': 'KeepMe',
            'avatar': (self._png_bytes(), 'avatar.png'),
        }, content_type='multipart/form-data')
        with self.app.app_context():
            char = Character.query.filter_by(name='KeepMe').one()
            cid, old_avatar = char.id, char.avatar_filename

        response = self.client.post(f'/character/edit/{cid}', data={
            'name': 'KeepMe',
            'avatar': (io.BytesIO(b'broken'), 'broken.png'),
        }, content_type='multipart/form-data')
        self.assertEqual(response.status_code, 400)
        with self.app.app_context():
            char = db.session.get(Character, cid)
            self.assertEqual(char.avatar_filename, old_avatar)
            self.assertTrue(os.path.exists(
                os.path.join(self.app.config['UPLOAD_FOLDER'], old_avatar)))


class AggregateTests(AppTestCase):
    def test_stats_maps_match_manual_counts(self):
        uid = self.make_user('alice')
        other = self.make_user('bob')
        cid = self.make_character(uid, name='A')
        cid2 = self.make_character(other, name='B')
        chat1 = self.make_chat(uid, cid)
        chat2 = self.make_chat(uid, cid)
        chat3 = self.make_chat(other, cid2)
        self.add_message(chat1, 'user', 'u1')
        self.add_message(chat1, 'assistant', 'a1', rating=1)
        self.add_message(chat1, 'assistant', 'a2', rating=-1)
        self.add_message(chat2, 'user', 'u2')
        self.add_message(chat3, 'user', 'u3')
        self.add_message(chat3, 'assistant', 'a3', rating=1)

        with self.app.app_context():
            c_stats = character_stats_map([cid, cid2])
            self.assertEqual(c_stats[cid], {'total_chats': 2, 'total_messages': 4, 'rating': 0})
            self.assertEqual(c_stats[cid2], {'total_chats': 1, 'total_messages': 2, 'rating': 1})

            u_stats = user_stats_map([uid, other])
            self.assertEqual(u_stats[uid], {'total_chats': 2, 'total_messages': 2})
            self.assertEqual(u_stats[other], {'total_chats': 1, 'total_messages': 1})

            # Свойства модели дают те же числа
            char = db.session.get(Character, cid)
            self.assertEqual(char.total_messages, 4)
            self.assertEqual(char.rating, 0)
            user = db.session.get(User, uid)
            self.assertEqual(user.total_messages, 2)

    def test_leaderboard_uses_aggregates(self):
        uid = self.make_user('alice')
        cid = self.make_character(uid, name='PublicHero')
        chat = self.make_chat(uid, cid)
        self.add_message(chat, 'user', 'hello')
        self.add_message(chat, 'assistant', 'hi', rating=1)
        self.login('alice')
        response = self.client.get('/leaderboard/')
        self.assertEqual(response.status_code, 200)
        self.assertIn('PublicHero', response.get_data(as_text=True))


class SchemaUpgradeTests(AppTestCase):
    def test_missing_columns_are_added(self):
        with self.app.app_context():
            db.session.execute(text('ALTER TABLE site_settings DROP COLUMN context_size'))
            db.session.execute(text('ALTER TABLE messages DROP COLUMN is_greeting'))
            db.session.commit()
            ensure_schema()
            from sqlalchemy import inspect
            cols = {c['name'] for c in inspect(db.engine).get_columns('site_settings')}
            self.assertIn('context_size', cols)
            msg_cols = {c['name'] for c in inspect(db.engine).get_columns('messages')}
            self.assertIn('is_greeting', msg_cols)
            # Значения по умолчанию проставлены
            s = SiteSettings.query.first()
            self.assertEqual(s.context_size, 8000)


if __name__ == '__main__':
    unittest.main()

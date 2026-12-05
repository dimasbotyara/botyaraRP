"""Общая база для тестов: временная SQLite-база и заглушки модели."""
import os
import tempfile
import unittest
from unittest.mock import patch

from app import create_app
from config import Config
from models import Character, Chat, Message, SiteSettings, User, db


class AppTestCase(unittest.TestCase):
    CSRF_ENABLED = False

    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        # admins.txt — во временную папку, фоновый поток выключен:
        # синхронизация на запросах остаётся и проверяется тестами.
        with patch.object(Config, 'SQLALCHEMY_DATABASE_URI', 'sqlite:///' + self.tempdir.name + '/test.db'), \
             patch.object(Config, 'UPLOAD_FOLDER', self.tempdir.name + '/uploads'), \
             patch.object(Config, 'LEGACY_UPLOAD_FOLDER', self.tempdir.name + '/legacy-static/uploads'), \
             patch.object(Config, 'ADMINS_FILE', self.tempdir.name + '/admins.txt'), \
             patch.object(Config, 'ADMINS_FILE_WATCH', False):
            self.app = create_app()
        self.app.config.update(TESTING=True, WTF_CSRF_ENABLED=self.CSRF_ENABLED)
        self.client = self.app.test_client()

    @property
    def admins_file(self):
        return self.app.config['ADMINS_FILE']

    def write_admins(self, content):
        with open(self.admins_file, 'w', encoding='utf-8') as f:
            f.write(content)
        # Сбрасываем mtime-кеш, чтобы правка в том же тике применилась.
        os.utime(self.admins_file, None)

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.drop_all()

    def make_user(self, username, password='password123', is_admin=False):
        with self.app.app_context():
            user = User(username=username, is_admin=is_admin)
            user.set_password(password)
            user.display_name = username
            db.session.add(user)
            db.session.commit()
            if is_admin:
                # Файл — источник прав: фиксируем админа и в admins.txt,
                # иначе синхронизация на следующем запросе снимет права.
                from services.admin_service import set_admin
                set_admin(user, True)
            return user.id

    def login(self, username, password='password123'):
        return self.client.post('/auth/login', data={'username': username, 'password': password})

    def make_character(self, creator_id, name='Hero', private=False, first_message=''):
        with self.app.app_context():
            char = Character(name=name, creator_id=creator_id, is_private=private,
                             first_message=first_message)
            db.session.add(char)
            db.session.commit()
            return char.id

    def make_chat(self, user_id, character_id, title='Test'):
        with self.app.app_context():
            chat = Chat(user_id=user_id, character_id=character_id, title=title)
            db.session.add(chat)
            db.session.commit()
            return chat.id

    def add_message(self, chat_id, role, content, **kwargs):
        with self.app.app_context():
            msg = Message(chat_id=chat_id, role=role, content=content, **kwargs)
            db.session.add(msg)
            db.session.commit()
            return msg.id

    def set_model(self, model='mock'):
        with self.app.app_context():
            SiteSettings.get_settings().rp_model = model
            db.session.commit()

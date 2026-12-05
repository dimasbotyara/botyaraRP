"""Миграции Alembic (аудит п. 47): свежая база, перевод старой базы
под управление миграциями и соответствие схемы моделям."""
import logging
import tempfile
import unittest
from unittest.mock import patch

from flask import Flask
from sqlalchemy import inspect, text

from config import Config
from models import SiteSettings, db
from tests.base import AppTestCase


class MigrationTests(AppTestCase):
    def test_fresh_database_is_migrated(self):
        with self.app.app_context():
            tables = set(inspect(db.engine).get_table_names())
            self.assertIn('alembic_version', tables)
            for table in ('users', 'characters', 'chats', 'messages', 'site_settings', 'bans', 'activity_logs'):
                self.assertIn(table, tables)
            version = db.session.execute(text('SELECT version_num FROM alembic_version')).scalar()
            self.assertTrue(version)

    def test_upgrade_is_idempotent(self):
        from flask_migrate import upgrade
        with self.app.app_context():
            upgrade()
            upgrade()
            self.assertEqual(SiteSettings.query.count(), 1)

    def test_upgrade_preserves_existing_logging_configuration(self):
        from flask_migrate import upgrade
        root = logging.getLogger()
        queue_logger = logging.getLogger('services.queue_service')
        handler = logging.NullHandler()
        original_level, original_disabled = root.level, queue_logger.disabled
        root.addHandler(handler)
        root.setLevel(logging.INFO)
        queue_logger.disabled = False
        try:
            with self.app.app_context():
                upgrade()
            self.assertIn(handler, root.handlers)
            self.assertTrue(queue_logger.isEnabledFor(logging.INFO))
        finally:
            root.removeHandler(handler)
            root.setLevel(original_level)
            queue_logger.disabled = original_disabled

    def test_schema_matches_models(self):
        from alembic.autogenerate import compare_metadata
        from alembic.migration import MigrationContext
        with self.app.app_context():
            with db.engine.connect() as conn:
                ctx = MigrationContext.configure(conn)
                diff = compare_metadata(ctx, db.metadata)
            self.assertEqual(diff, [], f'Схема разошлась с моделями: {diff}')

    def test_legacy_ai_roleplay_site_name_migrated_to_botyararp(self):
        from flask_migrate import downgrade, upgrade
        with self.app.app_context():
            s = SiteSettings.get_settings()
            s.site_name = 'AI Roleplay'
            db.session.commit()
            downgrade(revision='c3f1a2b4d5e6')
            upgrade()
            db.session.expire_all()
            self.assertEqual(SiteSettings.query.first().site_name, 'botyaraRP')


class LegacyAdoptionTests(unittest.TestCase):
    def test_old_database_without_alembic_version_is_adopted(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        uri = 'sqlite:///' + tmp.name + '/old.db'
        with patch.object(Config, 'SQLALCHEMY_DATABASE_URI', uri), \
             patch.object(Config, 'UPLOAD_FOLDER', tmp.name + '/uploads'), \
             patch.object(Config, 'LEGACY_UPLOAD_FOLDER', tmp.name + '/legacy-static/uploads'):
            # Имитируем старую базу: create_all без новых колонок
            legacy = Flask(__name__)
            legacy.config['SQLALCHEMY_DATABASE_URI'] = uri
            legacy.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
            db.init_app(legacy)
            with legacy.app_context():
                db.create_all()
                db.session.execute(text('ALTER TABLE site_settings DROP COLUMN context_size'))
                db.session.execute(text('ALTER TABLE messages DROP COLUMN is_greeting'))
                db.session.commit()

            from app import create_app
            app = create_app()
            with app.app_context():
                cols = {c['name'] for c in inspect(db.engine).get_columns('site_settings')}
                self.assertIn('context_size', cols)
                self.assertEqual(SiteSettings.query.first().context_size, 8000)
                version = db.session.execute(text('SELECT version_num FROM alembic_version')).scalar()
                self.assertTrue(version)
                db.session.remove()
                db.drop_all()


if __name__ == '__main__':
    unittest.main()

"""Восстановление бэкапов: слияние, конфликты id, битые архивы,
атомарность (аудит п. 34)."""
import io
import json
import os
import unittest
import zipfile
from unittest.mock import patch

from PIL import Image

from models import Character, Chat, Message, SiteSettings, User, db
from services.backup_service import create_backup, restore_backup
from tests.base import AppTestCase


class BackupRestoreTests(AppTestCase):
    def setUp(self):
        super().setUp()
        self.uid = self.make_user('alice')
        self.cid = self.make_character(self.uid, name='Hero', first_message='Hi')
        self.chat_id = self.make_chat(self.uid, self.cid, title='Adventure')
        self.add_message(self.chat_id, 'assistant', 'Hi', is_greeting=True)
        self.add_message(self.chat_id, 'user', 'Hello there')

    def _backup(self):
        with self.app.app_context():
            return create_backup(self.app.config['UPLOAD_FOLDER'],
                                 self.tempdir.name + '/test.db')

    def test_roundtrip_into_empty_database(self):
        backup_path = self._backup()
        # Очищаем базу и восстанавливаем
        with self.app.app_context():
            Message.query.delete()
            Chat.query.delete()
            Character.query.delete()
            User.query.delete()
            db.session.commit()

            success, message, stats = restore_backup(backup_path, self.app.config['UPLOAD_FOLDER'])
            self.assertTrue(success, message)
            self.assertEqual(stats['users_restored'], 1)
            self.assertEqual(stats['characters_restored'], 1)
            self.assertEqual(stats['chats_restored'], 1)
            self.assertEqual(stats['messages_restored'], 2)
            self.assertEqual(stats['skipped_invalid'], 0)

            user = User.query.filter_by(username='alice').one()
            self.assertTrue(user.check_password('password123'))
            char = Character.query.one()
            self.assertEqual(char.creator_id, user.id)
            chat = Chat.query.one()
            self.assertEqual(chat.character_id, char.id)
            greeting = Message.query.filter_by(role='assistant').one()
            self.assertTrue(greeting.is_greeting)

    def test_restore_is_idempotent(self):
        backup_path = self._backup()
        with self.app.app_context():
            success, _, stats = restore_backup(backup_path, self.app.config['UPLOAD_FOLDER'])
            self.assertTrue(success)
            self.assertEqual(stats['users_restored'], 0)
            self.assertEqual(stats['characters_restored'], 0)
            self.assertEqual(stats['chats_restored'], 0)
            self.assertEqual(stats['messages_restored'], 0)
            self.assertEqual(Message.query.count(), 2)

    def test_id_conflicts_do_not_overwrite_unrelated_rows(self):
        backup_path = self._backup()
        with self.app.app_context():
            # Локальные данные с теми же id, но другим содержимым
            Message.query.delete()
            Chat.query.delete()
            Character.query.delete()
            User.query.delete()
            db.session.commit()

            local = User(username='local', password_hash='x')
            db.session.add(local)
            db.session.commit()
            self.assertEqual(local.id, self.uid)  # тот же id, что у alice в бэкапе
            local_char = Character(name='Unrelated', creator_id=local.id)
            db.session.add(local_char)
            db.session.commit()
            self.assertEqual(local_char.id, self.cid)

            success, message, stats = restore_backup(backup_path, self.app.config['UPLOAD_FOLDER'])
            self.assertTrue(success, message)
            # Чужая строка не затронута
            self.assertEqual(db.session.get(Character, self.cid).name, 'Unrelated')
            # Данные бэкапа добавлены с новыми id
            restored = Character.query.filter_by(name='Hero').one()
            self.assertNotEqual(restored.id, self.cid)
            self.assertEqual(restored.creator_id, User.query.filter_by(username='alice').one().id)
            self.assertEqual(Message.query.count(), 2)

    def test_existing_password_is_preserved(self):
        backup_path = self._backup()
        with self.app.app_context():
            user = User.query.filter_by(username='alice').one()
            user.set_password('new-local-password')
            db.session.commit()
            success, _, _ = restore_backup(backup_path, self.app.config['UPLOAD_FOLDER'])
            self.assertTrue(success)
            user = User.query.filter_by(username='alice').one()
            self.assertTrue(user.check_password('new-local-password'))
            self.assertFalse(user.check_password('password123'))

    def test_dangling_references_are_skipped(self):
        data = {
            'version': 1,
            'users': [],
            'characters': [{'id': 1, 'name': 'Ghost', 'creator_id': 999}],
            'chats': [{'id': 1, 'user_id': 999, 'character_id': 999}],
            'messages': [{'id': 1, 'chat_id': 999, 'role': 'user', 'content': 'x'}],
            'bans': [{'id': 1, 'user_id': 999}],
        }
        zip_path = self.tempdir.name + '/dangling.zip'
        with zipfile.ZipFile(zip_path, 'w') as zf:
            zf.writestr('backup.json', json.dumps(data))
        with self.app.app_context():
            success, message, stats = restore_backup(zip_path, self.app.config['UPLOAD_FOLDER'])
            self.assertTrue(success)
            self.assertEqual(stats['skipped_invalid'], 4)
            self.assertEqual(Character.query.filter_by(name='Ghost').count(), 0)

    def test_corrupt_zip_reports_friendly_error(self):
        bad_path = self.tempdir.name + '/bad.zip'
        with open(bad_path, 'wb') as f:
            f.write(b'this is not a zip file')
        with self.app.app_context():
            success, message, stats = restore_backup(bad_path, self.app.config['UPLOAD_FOLDER'])
            self.assertFalse(success)
            self.assertIn('повреждён', message)

    def test_missing_json_reports_error(self):
        zip_path = self.tempdir.name + '/nojson.zip'
        with zipfile.ZipFile(zip_path, 'w') as zf:
            zf.writestr('readme.txt', 'nothing here')
        with self.app.app_context():
            success, message, _ = restore_backup(zip_path, self.app.config['UPLOAD_FOLDER'])
            self.assertFalse(success)
            self.assertIn('backup.json', message)

    def test_wrong_version_reports_error(self):
        zip_path = self.tempdir.name + '/v99.zip'
        with zipfile.ZipFile(zip_path, 'w') as zf:
            zf.writestr('backup.json', json.dumps({'version': 99}))
        with self.app.app_context():
            success, message, _ = restore_backup(zip_path, self.app.config['UPLOAD_FOLDER'])
            self.assertFalse(success)
            self.assertIn('99', message)

    def test_failure_rolls_back_everything(self):
        backup_path = self._backup()
        with self.app.app_context():
            Message.query.delete()
            Chat.query.delete()
            Character.query.delete()
            User.query.delete()
            db.session.commit()

            with patch('services.backup_service.restore_messages', side_effect=RuntimeError('boom')):
                success, message, _ = restore_backup(backup_path, self.app.config['UPLOAD_FOLDER'])
            self.assertFalse(success)
            # Ни одна секция не должна была закоммититься
            self.assertEqual(User.query.count(), 0)
            self.assertEqual(Character.query.count(), 0)
            self.assertEqual(Chat.query.count(), 0)

    def test_images_extracted_after_commit(self):
        uploads = self.app.config['UPLOAD_FOLDER']
        os.makedirs(uploads, exist_ok=True)
        Image.new('RGB', (16, 16), (30, 50, 70)).save(
            os.path.join(uploads, 'avatar.png'), 'PNG')
        backup_path = self._backup()
        os.remove(os.path.join(uploads, 'avatar.png'))
        with self.app.app_context():
            success, _, stats = restore_backup(backup_path, uploads)
            self.assertTrue(success)
            self.assertEqual(stats['images_added'], 1)
        self.assertTrue(os.path.exists(os.path.join(uploads, 'avatar.png')))

    def test_expanded_archive_limit_is_checked_before_database_changes(self):
        backup_path = os.path.join(self.tempdir.name, 'oversized-expanded.zip')
        with zipfile.ZipFile(backup_path, 'w', zipfile.ZIP_DEFLATED) as archive:
            archive.writestr('backup.json', json.dumps({'version': 1, 'users': []}))

        with self.app.app_context(), patch('services.backup_service.MAX_BACKUP_TOTAL_BYTES', 8):
            before = User.query.count()
            success, message, _ = restore_backup(backup_path, self.app.config['UPLOAD_FOLDER'])
            self.assertFalse(success)
            self.assertIn('ограничения', message)
            self.assertEqual(User.query.count(), before)

    def test_archive_file_size_is_checked_before_opening_zip(self):
        backup_path = os.path.join(self.tempdir.name, 'archive-too-large.zip')
        with zipfile.ZipFile(backup_path, 'w', zipfile.ZIP_DEFLATED) as archive:
            archive.writestr('backup.json', json.dumps({'version': 1, 'users': []}))

        with self.app.app_context(), patch('services.backup_service.MAX_BACKUP_ARCHIVE_BYTES', 1):
            before = User.query.count()
            success, message, _ = restore_backup(backup_path, self.app.config['UPLOAD_FOLDER'])
            self.assertFalse(success)
            self.assertIn('ограничения', message)
            self.assertEqual(User.query.count(), before)

    def test_archive_entry_count_is_limited(self):
        backup_path = os.path.join(self.tempdir.name, 'too-many-entries.zip')
        with zipfile.ZipFile(backup_path, 'w', zipfile.ZIP_DEFLATED) as archive:
            archive.writestr('backup.json', json.dumps({'version': 1, 'users': []}))
            archive.writestr('unused.txt', 'extra entry')

        with self.app.app_context(), patch('services.backup_service.MAX_BACKUP_ENTRIES', 1):
            before = User.query.count()
            success, message, _ = restore_backup(backup_path, self.app.config['UPLOAD_FOLDER'])
            self.assertFalse(success)
            self.assertIn('ограничения', message)
            self.assertEqual(User.query.count(), before)

    def test_suspicious_compression_ratio_is_rejected(self):
        backup_path = os.path.join(self.tempdir.name, 'high-ratio.zip')
        data = {'version': 1, 'users': [], 'padding': 'x' * 10_000}
        with zipfile.ZipFile(backup_path, 'w', zipfile.ZIP_DEFLATED) as archive:
            archive.writestr('backup.json', json.dumps(data))

        with self.app.app_context(), patch('services.backup_service.MAX_BACKUP_COMPRESSION_RATIO', 1):
            before = User.query.count()
            success, message, _ = restore_backup(backup_path, self.app.config['UPLOAD_FOLDER'])
            self.assertFalse(success)
            self.assertIn('ограничения', message)
            self.assertEqual(User.query.count(), before)

    def test_traversal_archive_member_is_rejected_before_database_changes(self):
        backup_path = os.path.join(self.tempdir.name, 'traversal.zip')
        with zipfile.ZipFile(backup_path, 'w', zipfile.ZIP_DEFLATED) as archive:
            archive.writestr('backup.json', json.dumps({'version': 1, 'users': []}))
            archive.writestr('uploads/../escape.png', b'not an image')

        with self.app.app_context():
            before = User.query.count()
            success, message, _ = restore_backup(backup_path, self.app.config['UPLOAD_FOLDER'])
            self.assertFalse(success)
            self.assertIn('ограничения', message)
            self.assertEqual(User.query.count(), before)
            self.assertFalse(os.path.exists(os.path.join(self.tempdir.name, 'escape.png')))

    def test_invalid_image_is_rejected_before_database_changes(self):
        backup_path = os.path.join(self.tempdir.name, 'invalid-image.zip')
        with zipfile.ZipFile(backup_path, 'w', zipfile.ZIP_DEFLATED) as archive:
            archive.writestr('backup.json', json.dumps({'version': 1, 'users': []}))
            archive.writestr('uploads/avatar.png', b'not a PNG image')

        with self.app.app_context():
            before = User.query.count()
            success, message, _ = restore_backup(backup_path, self.app.config['UPLOAD_FOLDER'])
            self.assertFalse(success)
            self.assertIn('ограничения', message)
            self.assertEqual(User.query.count(), before)

    def test_restore_normalizes_legacy_ai_roleplay_site_name(self):
        zip_path = self.tempdir.name + '/legacy_name.zip'
        with zipfile.ZipFile(zip_path, 'w') as zf:
            zf.writestr('backup.json', json.dumps({
                'version': 1,
                'site_settings': {'site_name': 'AI Roleplay'},
                'users': [],
                'characters': [],
                'chats': [],
                'messages': [],
                'bans': [],
            }))
        with self.app.app_context():
            success, _, _ = restore_backup(zip_path, self.app.config['UPLOAD_FOLDER'])
            self.assertTrue(success)
            self.assertEqual(SiteSettings.query.first().site_name, 'botyaraRP')


if __name__ == '__main__':
    unittest.main()

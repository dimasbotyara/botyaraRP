"""Доступ к аватарам и миграция из прежнего публичного каталога."""
import os
import tempfile
import unittest

from PIL import Image

from models import Character, db
from services.avatar_storage import avatar_path, prepare_avatar_storage
from tests.base import AppTestCase


class AvatarAccessTests(AppTestCase):
    def setUp(self):
        super().setUp()
        self.alice = self.make_user('alice')
        self.bob = self.make_user('bob')
        self.public_id = self.make_character(self.alice, name='Public avatar')
        self.private_id = self.make_character(self.bob, name='Private avatar', private=True)
        self.public_filename = 'public-test.png'
        self.private_filename = 'private-test.png'

        upload_folder = self.app.config['UPLOAD_FOLDER']
        os.makedirs(upload_folder, exist_ok=True)
        Image.new('RGB', (12, 12), (20, 80, 140)).save(
            os.path.join(upload_folder, self.public_filename), 'PNG')
        Image.new('RGB', (12, 12), (140, 80, 20)).save(
            os.path.join(upload_folder, self.private_filename), 'PNG')
        with self.app.app_context():
            db.session.get(Character, self.public_id).avatar_filename = self.public_filename
            db.session.get(Character, self.private_id).avatar_filename = self.private_filename
            db.session.commit()
        self.login('alice')

    def test_public_avatar_is_available_without_login(self):
        self.client.post('/auth/logout')
        response = self.client.get(f'/character/avatar/{self.public_id}')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.mimetype, 'image/png')
        self.assertIn('public', response.headers['Cache-Control'])
        self.assertIn('max-age=0', response.headers['Cache-Control'])
        response.close()

    def test_private_avatar_is_visible_only_to_owner_or_admin(self):
        self.client.post('/auth/logout')
        self.assertEqual(self.client.get(f'/character/avatar/{self.private_id}').status_code, 404)

        self.login('alice')
        self.assertEqual(self.client.get(f'/character/avatar/{self.private_id}').status_code, 404)

        self.client.post('/auth/logout')
        self.login('bob')
        response = self.client.get(f'/character/avatar/{self.private_id}')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers['Cache-Control'], 'private, no-store')
        response.close()

    def test_pages_and_search_api_use_access_checked_avatar_route(self):
        page = self.client.get('/')
        self.assertEqual(page.status_code, 200)
        self.assertIn(f'src="/character/avatar/{self.public_id}"', page.get_data(as_text=True))

        response = self.client.get('/api/search_characters?q=Public')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json[0]['avatar_url'], f'/character/avatar/{self.public_id}')
        self.assertNotIn('avatar_filename', response.json[0])

    def test_upload_is_not_reachable_from_flask_static(self):
        response = self.client.get(f'/static/uploads/{self.private_filename}')
        self.assertEqual(response.status_code, 404)

    def test_invalid_database_filename_cannot_escape_storage(self):
        secret = os.path.join(self.tempdir.name, 'secret.png')
        Image.new('RGB', (8, 8), (1, 2, 3)).save(secret, 'PNG')
        with self.app.app_context():
            db.session.get(Character, self.private_id).avatar_filename = '../secret.png'
            db.session.commit()
        self.assertEqual(self.client.get(f'/character/avatar/{self.private_id}').status_code, 404)


class AvatarStorageMigrationTests(unittest.TestCase):
    def test_legacy_static_directory_moves_outside_public_root(self):
        with tempfile.TemporaryDirectory() as tempdir:
            static_folder = os.path.join(tempdir, 'static')
            legacy_folder = os.path.join(static_folder, 'uploads')
            upload_folder = os.path.join(tempdir, 'instance', 'uploads')
            os.makedirs(legacy_folder)
            legacy_file = os.path.join(legacy_folder, 'old-avatar.png')
            Image.new('RGB', (10, 10), (50, 60, 70)).save(legacy_file, 'PNG')

            prepare_avatar_storage(upload_folder, legacy_folder, static_folder)

            self.assertFalse(os.path.exists(legacy_folder))
            self.assertTrue(os.path.isfile(os.path.join(upload_folder, 'old-avatar.png')))
            self.assertEqual(
                avatar_path(upload_folder, 'old-avatar.png'),
                os.path.join(upload_folder, 'old-avatar.png'),
            )

    def test_upload_storage_inside_static_is_rejected(self):
        with tempfile.TemporaryDirectory() as tempdir:
            static_folder = os.path.join(tempdir, 'static')
            upload_folder = os.path.join(static_folder, 'uploads')
            with self.assertRaises(RuntimeError):
                prepare_avatar_storage(upload_folder, None, static_folder)

    def test_avatar_path_rejects_traversal_and_symlinks(self):
        with tempfile.TemporaryDirectory() as tempdir:
            upload_folder = os.path.join(tempdir, 'uploads')
            os.makedirs(upload_folder)
            outside = os.path.join(tempdir, 'outside.png')
            Image.new('RGB', (5, 5)).save(outside, 'PNG')
            self.assertIsNone(avatar_path(upload_folder, '../outside.png'))

            link = os.path.join(upload_folder, 'linked.png')
            try:
                os.symlink(outside, link)
            except (OSError, NotImplementedError):
                self.skipTest('symlinks are not supported in this environment')
            self.assertIsNone(avatar_path(upload_folder, 'linked.png'))


if __name__ == '__main__':
    unittest.main()

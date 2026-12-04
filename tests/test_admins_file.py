"""Администраторы из admins.txt: парсинг, живая синхронизация файл <-> БД,
выдача прав через сайт и CLI, права при регистрации."""
import os
import time
import unittest

from models import User, db
from services.admin_service import (
    _start_watcher,
    ensure_admins_file,
    parse_admin_names,
    stop_watcher,
    sync_from_file,
)
from tests.base import AppTestCase


class ParseAdminNamesTests(unittest.TestCase):
    def test_spaces_newlines_commas_and_mixed(self):
        text = 'alice bob,carol, dave\nerin;frank\n grace,heidi  ivan\n'
        self.assertEqual(parse_admin_names(text),
                         ['alice', 'bob', 'carol', 'dave', 'erin', 'frank', 'grace', 'heidi', 'ivan'])

    def test_case_and_duplicates(self):
        self.assertEqual(parse_admin_names('Alice ALICE aLiCe, bob'), ['alice', 'bob'])

    def test_comments_and_blank_lines(self):
        text = '# заголовок\n\nalice # сосед\n  # строка-комментарий\nbob\n'
        self.assertEqual(parse_admin_names(text), ['alice', 'bob'])

    def test_empty(self):
        self.assertEqual(parse_admin_names('  \n\t# только комментарий\n'), [])


class AdminsFileBase(AppTestCase):
    def is_admin(self, username):
        with self.app.app_context():
            user = User.query.filter_by(username=username).one()
            return bool(user.is_admin)

    def file_content(self):
        with open(self.admins_file, encoding='utf-8') as f:
            return f.read()


class AdminsFileSyncTests(AdminsFileBase):
    def test_file_created_on_startup(self):
        self.assertTrue(os.path.exists(self.admins_file))
        self.assertIn('#', self.file_content())

    def test_file_grants_admin_on_next_request(self):
        self.make_user('alice')
        self.assertFalse(self.is_admin('alice'))
        self.write_admins('alice\n')
        self.client.get('/healthz')  # любой запрос применяет изменения
        self.assertTrue(self.is_admin('alice'))

    def test_file_revokes_admin_on_next_request(self):
        self.make_user('admin', is_admin=True)
        self.assertTrue(self.is_admin('admin'))
        self.write_admins('# пусто\n')
        self.client.get('/healthz')
        self.assertFalse(self.is_admin('admin'))

    def test_mixed_separators_apply(self):
        self.make_user('alice')
        self.make_user('bob')
        self.make_user('carol')
        self.write_admins('ALICE, bob\ncarol alice\n')
        self.client.get('/healthz')
        for name in ('alice', 'bob', 'carol'):
            self.assertTrue(self.is_admin(name), name)

    def test_unknown_nick_kept_and_applied_on_registration(self):
        self.write_admins('newguy, alice\n')
        self.make_user('alice')
        response = self.client.post('/auth/register', data={
            'username': 'newguy', 'password': 'password123'})
        self.assertEqual(response.status_code, 302)
        self.assertTrue(self.is_admin('newguy'))
        self.assertIn('alice', self.file_content())

    def test_registration_without_file_entry_is_not_admin(self):
        self.client.post('/auth/register', data={
            'username': 'dimasbotyara', 'password': 'password123'})
        self.assertFalse(self.is_admin('dimasbotyara'))

    def test_deleted_file_recreated_from_db_admins(self):
        self.make_user('admin', is_admin=True)
        os.unlink(self.admins_file)
        self.client.get('/healthz')
        self.assertTrue(os.path.exists(self.admins_file))
        self.assertIn('admin', parse_admin_names(self.file_content()))
        self.assertTrue(self.is_admin('admin'))

    def test_first_creation_seeds_existing_db_admins(self):
        self.make_user('admin', is_admin=True)
        os.unlink(self.admins_file)
        with self.app.app_context():
            ensure_admins_file(self.app)
        self.assertIn('admin', parse_admin_names(self.file_content()))

    def test_background_watcher_applies_changes(self):
        self.make_user('alice')
        self.app.config['ADMINS_WATCH_INTERVAL'] = 0.05
        _start_watcher(self.app)
        try:
            self.write_admins('alice\n')
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                if self.is_admin('alice'):
                    break
                time.sleep(0.05)
            self.assertTrue(self.is_admin('alice'))
        finally:
            stop_watcher(self.app)


class AdminsFileSiteTests(AdminsFileBase):
    def setUp(self):
        super().setUp()
        self.admin = self.make_user('admin', is_admin=True)
        self.alice = self.make_user('alice')
        self.login('admin')

    def test_grant_via_site_updates_file_and_db(self):
        response = self.client.post(f'/admin/user/{self.alice}/admin', json={'is_admin': True})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json['is_admin'])
        self.assertTrue(self.is_admin('alice'))
        names = parse_admin_names(self.file_content())
        self.assertIn('alice', names)
        self.assertIn('admin', names)  # выдающий админ не потерялся

    def test_revoke_via_site_updates_file_and_db(self):
        self.client.post(f'/admin/user/{self.alice}/admin', json={'is_admin': True})
        response = self.client.post(f'/admin/user/{self.alice}/admin', json={'is_admin': False})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(self.is_admin('alice'))
        self.assertNotIn('alice', parse_admin_names(self.file_content()))

    def test_cannot_change_own_rights(self):
        response = self.client.post(f'/admin/user/{self.admin}/admin', json={'is_admin': False})
        self.assertEqual(response.status_code, 400)
        self.assertTrue(self.is_admin('admin'))

    def test_non_admin_cannot_grant(self):
        self.client.post('/auth/logout')
        self.login('alice')
        response = self.client.post(f'/admin/user/{self.alice}/admin', json={'is_admin': True})
        self.assertEqual(response.status_code, 302)  # редирект из admin_required
        self.assertFalse(self.is_admin('alice'))

    def test_comments_and_unknown_nicks_preserved_on_grant(self):
        self.write_admins('# мой список\nfuture_user\nadmin\n')
        self.client.get('/healthz')
        self.client.post(f'/admin/user/{self.alice}/admin', json={'is_admin': True})
        content = self.file_content()
        self.assertIn('# мой список', content)
        names = parse_admin_names(content)
        self.assertIn('future_user', names)
        self.assertIn('alice', names)

    def test_users_page_has_toggle_buttons(self):
        html = self.client.get('/admin/users').get_data(as_text=True)
        self.assertIn('toggleAdmin', html)
        self.assertIn('admins.txt', html)


class AdminsFileCliTests(AdminsFileBase):
    def test_cli_make_and_revoke_admin_update_file(self):
        self.make_user('alice')
        runner = self.app.test_cli_runner()
        result = runner.invoke(args=['make-admin', 'alice'])
        self.assertEqual(result.exit_code, 0)
        self.assertIn('alice', parse_admin_names(self.file_content()))
        self.assertTrue(self.is_admin('alice'))
        # Синхронизация не должна откатывать выданные через CLI права
        with self.app.app_context():
            sync_from_file(self.app, force=True)
        self.assertTrue(self.is_admin('alice'))

        result = runner.invoke(args=['revoke-admin', 'alice'])
        self.assertEqual(result.exit_code, 0)
        self.assertNotIn('alice', parse_admin_names(self.file_content()))
        self.assertFalse(self.is_admin('alice'))


if __name__ == '__main__':
    unittest.main()

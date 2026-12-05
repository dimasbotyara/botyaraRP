"""Regression tests for backup preferences and literal LIKE searches."""
import os
import zipfile
import json

from flask import g

from models import Character, User, db
from routes.chat import _is_default_chat_title
from services.backup_service import create_backup, restore_backup, restore_users
from services.search import escape_like
from tests.base import AppTestCase


class PlanFixTests(AppTestCase):
    def test_default_title_matches_all_locales_exactly(self):
        self.assertTrue(_is_default_chat_title('', 7))
        self.assertTrue(_is_default_chat_title('Чат №7', 7))
        self.assertTrue(_is_default_chat_title('Chat #7', 7))
        self.assertFalse(_is_default_chat_title('Chat #7: My story', 7))
        self.assertFalse(_is_default_chat_title('Chat #8', 7))

    def test_like_treats_wildcards_and_backslash_literally(self):
        uid = self.make_user('searcher')
        with self.app.app_context():
            db.session.add_all([Character(name=name, creator_id=uid) for name in
                                ('100% real', '100 percent', 'under_score', 'underXscore', r'a\b', 'axb')])
            db.session.commit()
            for term, expected in [('%', '100% real'), ('_', 'under_score'), ('\\', r'a\b')]:
                matches = Character.query.filter(Character.name.ilike(
                    f'%{escape_like(term)}%', escape='\\')).all()
                self.assertEqual([c.name for c in matches], [expected])

    def test_backup_language_roundtrip_and_legacy_merge(self):
        uid = self.make_user('alice')
        with self.app.app_context():
            user = db.session.get(User, uid)
            user.language = 'en'
            db.session.commit()
            path = create_backup(self.app.config['UPLOAD_FOLDER'], os.path.join(self.tempdir.name, 'test.db'))
            user.language = 'ru'
            db.session.commit()
            ok, message, _ = restore_backup(path, self.app.config['UPLOAD_FOLDER'])
            self.assertTrue(ok, message)
            self.assertEqual(user.language, 'en')
            stats = {'skipped_invalid': 0, 'users_restored': 0}
            restore_users([{'id': uid, 'username': 'alice'}], stats)
            self.assertEqual(user.language, 'en')
            db.session.delete(user)
            db.session.commit()
            ok, message, _ = restore_backup(path, self.app.config['UPLOAD_FOLDER'])
            self.assertTrue(ok, message)
            self.assertEqual(User.query.filter_by(username='alice').one().language, 'en')

    def test_restore_warning_is_localized(self):
        path = os.path.join(self.tempdir.name, 'invalid.zip')
        with zipfile.ZipFile(path, 'w') as archive:
            archive.writestr('backup.json', json.dumps({'version': 1, 'users': [{}]}))
        with self.app.app_context():
            g.locale = 'en'
            ok, message, stats = restore_backup(path, self.app.config['UPLOAD_FOLDER'])
            self.assertTrue(ok, message)
            self.assertEqual(stats['skipped_invalid'], 1)
            self.assertIn('records with broken references skipped: 1', message)

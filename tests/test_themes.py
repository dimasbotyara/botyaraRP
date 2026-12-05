"""Мульти-темный движок и семантические CSS-токены (Этап 1 PLAN.md)."""
import os
import re
import unittest

from models import User, db
from routes.settings import ACCENT_COLORS, ALLOWED_THEME_IDS, THEME_BY_ID, THEMES, resolve_accent, resolve_theme
from tests.base import AppTestCase

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))


class ThemeTokensTests(unittest.TestCase):
    def test_all_registered_themes_have_css_blocks(self):
        tokens_path = os.path.join(ROOT_DIR, 'static', 'css', 'tokens.css')
        with open(tokens_path, encoding='utf-8') as f:
            css = f.read()
        for theme in THEMES:
            selector = f':root[data-theme="{theme["id"]}"]'
            self.assertIn(selector, css, f'В tokens.css нет блока для темы {theme["id"]}')
            self.assertIn(theme['bg'], css)
            self.assertIn(theme['mantle'], css)

    def test_component_css_files_do_not_depend_on_ctp_variables(self):
        css_dir = os.path.join(ROOT_DIR, 'static', 'css')
        for filename in sorted(os.listdir(css_dir)):
            if not filename.endswith('.css') or filename == 'tokens.css':
                continue
            path = os.path.join(css_dir, filename)
            with open(path, encoding='utf-8') as f:
                content = f.read()
            self.assertNotIn('--ctp-', content, f'{filename} всё ещё напрямую ссылается на --ctp-*')

    def test_resolve_helpers_fall_back_safely(self):
        self.assertEqual(resolve_theme('gruvbox-dark'), 'gruvbox-dark')
        self.assertEqual(resolve_theme('unknown-theme'), 'dark')
        self.assertEqual(resolve_theme(None), 'dark')
        self.assertEqual(resolve_accent('peach'), 'peach')
        self.assertEqual(resolve_accent('neon-lime'), 'mauve')
        self.assertEqual(len(ACCENT_COLORS), 14)


class ThemeSwitchingTests(AppTestCase):
    def setUp(self):
        super().setUp()
        self.uid = self.make_user('alice')
        self.login('alice')

    def test_all_themes_render_in_settings_overlay(self):
        html = self.client.get('/?panel=settings').get_data(as_text=True)
        rendered = re.findall(r'name="theme" value="([a-z0-9-]+)"', html)
        self.assertEqual(rendered, ALLOWED_THEME_IDS)

    def test_can_save_every_theme_including_long_ids(self):
        for theme_id in ALLOWED_THEME_IDS:
            resp = self.client.post('/settings/update', json={'field': 'theme', 'value': theme_id})
            self.assertEqual(resp.status_code, 200)
            self.assertTrue(resp.get_json()['success'])

            html = self.client.get('/').get_data(as_text=True)
            self.assertIn(f'data-theme="{theme_id}"', html)
            expected_mantle = THEME_BY_ID[theme_id]['mantle']
            self.assertIn(f'<meta name="theme-color" content="{expected_mantle}">', html)

        with self.app.app_context():
            user = db.session.get(User, self.uid)
            self.assertEqual(user.theme, ALLOWED_THEME_IDS[-1])

    def test_invalid_theme_and_corrupted_db_value_are_safe(self):
        self.client.post('/settings/update', json={'field': 'theme', 'value': 'tokyo-night'})
        self.client.post('/settings/update', json={'field': 'theme', 'value': 'not-a-theme'})
        with self.app.app_context():
            user = db.session.get(User, self.uid)
            self.assertEqual(user.theme, 'tokyo-night')
            # Даже если в БД оказалось неизвестное значение, шаблон откатится к dark/mauve
            user.theme = 'deleted-theme'
            user.accent_color = 'bad-color'
            db.session.commit()

        html = self.client.get('/').get_data(as_text=True)
        self.assertIn('data-theme="dark"', html)
        self.assertIn('--accent: var(--accent-mauve);', html)


if __name__ == '__main__':
    unittest.main()

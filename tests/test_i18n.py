"""Локализация RU/EN и оверлей настроек.

Проверяем: автоопределение по Accept-Language, приоритеты cookie и
настройки аккаунта, переключение языка, перевод ключевых страниц,
корректность плюрализации и редирект /settings/ на оверлей.
"""
import ast
import re
import unittest
from pathlib import Path

from flask import g

from i18n import _from_header, get_locale, normalize_language, set_locale_override, t, tn
from models import Chat, User, db
from tests.base import AppTestCase

EN_HEADERS = {'Accept-Language': 'en-US,en;q=0.9'}
RU_HEADERS = {'Accept-Language': 'ru-RU,ru;q=0.9,en;q=0.5'}


class LanguageHelpersTests(unittest.TestCase):
    def test_normalize(self):
        self.assertEqual(normalize_language('RU'), 'ru')
        self.assertEqual(normalize_language('en-GB'), 'en')
        self.assertEqual(normalize_language('en'), 'en')
        self.assertIsNone(normalize_language('de-DE'))
        self.assertIsNone(normalize_language(''))
        self.assertIsNone(normalize_language(None))

    def test_accept_language_parsing(self):
        self.assertEqual(_from_header('ru-RU,ru;q=0.9,en-US;q=0.8'), 'ru')
        self.assertEqual(_from_header('de-DE,de;q=0.9'), None)
        self.assertEqual(_from_header('de-DE,fr;q=0.9,en;q=0.4'), 'en')
        # Более высокий q побеждает, а не порядок в заголовке
        self.assertEqual(_from_header('ru;q=0.2,en;q=0.9'), 'en')

    def test_default_language_is_russian(self):
        self.assertEqual(t('main.title'), 'Главная страница' if False else 'Персонажи')
        self.assertEqual(t('nav.settings'), 'Настройки')

    def test_dictionaries_have_same_keys(self):
        from i18n import EN, RU
        self.assertEqual(set(RU), set(EN), 'Словари RU и EN разошлись по ключам')

    def test_translation_registry_preserves_public_dictionaries(self):
        from i18n import EN, LANGUAGES, RU, TRANSLATIONS
        from translations.en import EN as EN_SOURCE
        from translations.ru import RU as RU_SOURCE

        self.assertEqual(set(LANGUAGES), set(TRANSLATIONS))
        self.assertIs(RU, RU_SOURCE)
        self.assertIs(EN, EN_SOURCE)
        self.assertIs(TRANSLATIONS['ru'], RU_SOURCE)
        self.assertIs(TRANSLATIONS['en'], EN_SOURCE)

    def test_dictionaries_have_no_duplicate_keys(self):
        # Python silently overwrites duplicate literals, so compare the source keys.
        root = Path(__file__).resolve().parents[1]
        for lang in ('ru', 'en'):
            with self.subTest(lang=lang):
                tree = ast.parse((root / 'translations' / f'{lang}.py').read_text(encoding='utf-8'))
                assignment = next(node for node in tree.body if isinstance(node, ast.Assign))
                keys = [ast.literal_eval(key) for key in assignment.value.keys]
                self.assertEqual(len(keys), len(set(keys)), f'Duplicate translation keys in {lang}')

    def test_placeholders_resolve(self):
        self.assertEqual(t('chat.default_title', id=7), 'Чат №7')
        self.assertEqual(t('unknown.key.xyz'), 'unknown.key.xyz')


class PluralTests(AppTestCase):
    def test_russian_plural_forms(self):
        with self.app.test_request_context('/', headers=EN_HEADERS):
            set_locale_override('ru')
            self.assertEqual(tn('chat.messages_count', 1), '1 сообщение')
            self.assertEqual(tn('chat.messages_count', 3), '3 сообщения')
            self.assertEqual(tn('chat.messages_count', 11), '11 сообщений')
            self.assertEqual(tn('chat.messages_count', 21), '21 сообщение')

    def test_english_plural_forms(self):
        with self.app.test_request_context('/', headers=EN_HEADERS):
            set_locale_override('en')
            self.assertEqual(tn('chat.messages_count', 1), '1 message')
            self.assertEqual(tn('chat.messages_count', 2), '2 messages')
            self.assertEqual(tn('chat.messages_count', 0), '0 messages')


class LocaleDetectionTests(AppTestCase):
    def test_browser_locale_is_used_for_english(self):
        response = self.client.get('/auth/login', headers=EN_HEADERS)
        html = response.get_data(as_text=True)
        self.assertIn('Sign in', html)
        self.assertIn('lang="en"', html)
        self.assertNotIn('Вход', html)

    def test_browser_locale_is_used_for_russian(self):
        response = self.client.get('/auth/login', headers=RU_HEADERS)
        html = response.get_data(as_text=True)
        self.assertIn('Вход', html)
        self.assertIn('lang="ru"', html)

    def test_unsupported_browser_locale_falls_back_to_default(self):
        response = self.client.get('/auth/login', headers={'Accept-Language': 'de-DE'})
        self.assertIn('lang="ru"', response.get_data(as_text=True))

    def test_explicit_switch_on_login_page_sets_cookie(self):
        response = self.client.get('/auth/login?lang=en')
        self.assertIn('lang=en', response.headers.get('Set-Cookie', ''))
        self.assertIn('Sign in', response.get_data(as_text=True))

    def test_detected_language_is_not_pinned_in_cookie(self):
        # Автоопределение не фиксируется: иначе смена локали в браузере
        # перестала бы влиять на язык сайта.
        response = self.client.get('/auth/login', headers=EN_HEADERS)
        self.assertNotIn('lang=en', response.headers.get('Set-Cookie', ''))
        self.assertEqual(response.headers.get('Content-Language', ''), '')
        response = self.client.get('/auth/login', headers=RU_HEADERS)
        self.assertIn('lang="ru"', response.get_data(as_text=True))


class AuthenticatedLanguageTests(AppTestCase):
    def setUp(self):
        super().setUp()
        self.make_user('alice')

    def test_user_without_choice_gets_browser_language(self):
        # Первый визит с английским браузером: язык фиксируется при входе.
        self.client.post('/auth/login', data={'username': 'alice', 'password': 'password123'},
                         headers=EN_HEADERS)
        html = self.client.get('/', headers=EN_HEADERS).get_data(as_text=True)
        self.assertIn('Characters', html)
        self.assertIn('Create character', html)

    def test_explicit_choice_wins_over_browser_header(self):
        # Явный выбор (?lang=) важнее заголовка браузера, пока живёт cookie.
        self.login('alice')
        self.client.get('/auth/login?lang=en')
        html = self.client.get('/', headers=RU_HEADERS).get_data(as_text=True)
        self.assertIn('Characters', html)
        # Автоопределение работает, пока выбора нет: заходим «чистым» клиентом
        # на страницу входа (гостей с главной уводит на логин).
        fresh = self.app.test_client()
        html = fresh.get('/auth/login', headers=EN_HEADERS).get_data(as_text=True)
        self.assertIn('lang="en"', html)

    def test_switch_language_in_settings_overlay(self):
        self.login('alice')
        response = self.client.post('/settings/update', json={'field': 'language', 'value': 'en'})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json()['success'])
        self.assertIn('lang=en', response.headers.get('Set-Cookie', ''))
        with self.app.app_context():
            self.assertEqual(User.query.filter_by(username='alice').one().language, 'en')
        # Cookie побеждает заголовок браузера и после смены
        html = self.client.get('/', headers=RU_HEADERS).get_data(as_text=True)
        self.assertIn('Characters', html)

    def test_unknown_language_is_rejected(self):
        self.login('alice')
        response = self.client.post('/settings/update', json={'field': 'language', 'value': 'xx'})
        self.assertEqual(response.status_code, 200)
        with self.app.app_context():
            self.assertIsNone(User.query.filter_by(username='alice').one().language)

    def test_other_language_settings_still_work(self):
        self.login('alice')
        response = self.client.post('/settings/update', json={'field': 'theme', 'value': 'light'})
        self.assertEqual(response.status_code, 200)
        html = self.client.get('/', headers=EN_HEADERS).get_data(as_text=True)
        self.assertIn('data-theme="light"', html)


class SettingsOverlayTests(AppTestCase):
    def setUp(self):
        super().setUp()
        uid = self.make_user('alice')
        cid = self.make_character(uid)
        self.chat_id = self.make_chat(uid, cid)
        self.login('alice')

    def test_overlay_is_present_on_every_page_for_logged_in_users(self):
        html = self.client.get('/', headers=EN_HEADERS).get_data(as_text=True)
        self.assertIn('id="settings-overlay"', html)
        self.assertIn('id="settings-panel"', html)
        self.assertIn('role="dialog"', html)
        # По умолчанию панель закрыта, открывается кнопкой в навигации
        self.assertNotIn('settings-overlay open', html)
        self.assertIn('openSettingsPanel()', html)

    def test_direct_settings_url_opens_overlay(self):
        response = self.client.get('/settings/')
        self.assertEqual(response.status_code, 302)
        self.assertIn('/?panel=settings', response.headers['Location'])
        html = self.client.get('/?panel=settings', headers=EN_HEADERS).get_data(as_text=True)
        self.assertIn('settings-overlay open', html)
        # Под оверлеем — настоящая страница приложения
        self.assertIn('character-card', html)

    def test_language_switch_controls_are_in_overlay(self):
        html = self.client.get('/?panel=settings', headers=EN_HEADERS).get_data(as_text=True)
        self.assertIn('name="language"', html)
        self.assertIn('saveSetting(\'language\', \'ru\')', html)
        self.assertIn('saveSetting(\'language\', \'en\')', html)

    def test_chat_page_has_overlay_and_english_strings(self):
        self.client.post('/settings/update', json={'field': 'language', 'value': 'en'})
        html = self.client.get('/chat/character/1', headers=EN_HEADERS).get_data(as_text=True)
        self.assertIn('id="settings-overlay"', html)
        self.assertIn('New chat', html)
        self.assertIn('Send message', html)

    def test_accent_colors_render_in_overlay(self):
        # Регрессия: после удаления отдельной страницы настроек список
        # accent_colors перестал передаваться, и секция цветов была пустой.
        html = self.client.get('/', headers=EN_HEADERS).get_data(as_text=True)
        colors = re.findall(r'name="accent_color" value="([a-z]+)"', html)
        self.assertEqual(len(colors), 14, colors)
        self.assertIn('mauve', colors)
        self.assertIn('blue', colors)

    def test_settings_panel_not_rendered_for_guests(self):
        client = self.app.test_client()
        html = client.get('/auth/login', headers=EN_HEADERS).get_data(as_text=True)
        self.assertNotIn('id="settings-overlay"', html)

    def test_settings_hint_removed_and_icons_added(self):
        html_ru = self.client.get('/?panel=settings', headers=RU_HEADERS).get_data(as_text=True)
        self.assertNotIn('Кликните вне окна', html_ru)
        self.assertNotIn('settings-panel-hint', html_ru)
        for icon in ('#settings', '#globe', '#moon', '#palette', '#user', '#sparkles', '#shield', '#atSign', '#calendar'):
            self.assertIn(icon, html_ru)
        self.assertNotIn('⚙️', html_ru)
        # По умолчанию лимит токенов выключен и не показывается
        self.assertNotIn('Лимит токенов/час:', html_ru)

        self.client.post('/settings/update', json={'field': 'language', 'value': 'en'})
        html_en = self.client.get('/?panel=settings', headers=EN_HEADERS).get_data(as_text=True)
        self.assertNotIn('Click outside the panel', html_en)
        self.assertNotIn('⚙️', html_en)

    def test_auth_language_links_preserve_next_param(self):
        client = self.app.test_client()
        html = client.get('/auth/login?next=/leaderboard/', headers=RU_HEADERS).get_data(as_text=True)
        self.assertIn('lang=en', html)
        self.assertIn('next=/leaderboard/', html)


class PageTranslationTests(AppTestCase):
    def setUp(self):
        super().setUp()
        self.uid = self.make_user('alice')
        self.cid = self.make_character(self.uid, name='Alice')
        self.make_chat(self.uid, self.cid)
        self.login('alice')
        # Явный выбор английского в оверлее настроек.
        self.client.post('/settings/update', json={'field': 'language', 'value': 'en'})

    def _page(self, path):
        return self.client.get(path, headers=EN_HEADERS).get_data(as_text=True)

    def test_leaderboard_translated(self):
        html = self._page('/leaderboard/')
        for text in ('Leaderboard', 'By messages', 'By rating', 'No users yet', 'Registered'):
            self.assertIn(text, html)

    def test_profile_translated(self):
        html = self._page('/profile/alice')
        for text in ('Messages', 'Chats', 'Characters', 'Rating', 'Joined'):
            self.assertIn(text, html)

    def test_character_form_translated(self):
        html = self._page('/character/create')
        for text in ('Create character', 'Character name', 'Private character'):
            self.assertIn(text, html)

    def test_russian_by_default(self):
        self.client.post('/settings/update', json={'field': 'language', 'value': 'ru'})
        html = self.client.get('/leaderboard/').get_data(as_text=True)
        self.assertIn('Таблица лидеров', html)
        self.assertIn('По сообщениям', html)

    def test_js_dictionary_is_injected(self):
        html = self._page('/')
        self.assertIn('window.I18N = ', html)
        self.assertIn('"js.copied"', html)
        self.assertIn('"chat.messages_count"', html)


class ServerMessageTranslationTests(AppTestCase):
    def setUp(self):
        super().setUp()
        self.uid = self.make_user('alice')

    def test_api_error_is_translated(self):
        self.login('alice')
        self.client.post('/settings/update', json={'field': 'language', 'value': 'en'})
        cid = self.make_character(self.uid)
        chat_id = self.make_chat(self.uid, cid)
        response = self.client.post(f'/chat/send/{chat_id}', json={'message': ''},
                                    headers=EN_HEADERS)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.get_json()['error'], 'The message is empty')

    def test_new_chat_title_follows_interface_language(self):
        self.login('alice')
        self.client.post('/settings/update', json={'field': 'language', 'value': 'en'})
        cid = self.make_character(self.uid)
        response = self.client.post(f'/chat/create/{cid}')
        self.assertTrue(response.get_json()['success'])
        with self.app.app_context():
            chat = db.session.get(Chat, response.get_json()['chat_id'])
            self.assertTrue(chat.title.startswith('Chat #'), chat.title)


if __name__ == '__main__':
    unittest.main()

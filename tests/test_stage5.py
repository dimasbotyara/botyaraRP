"""Ролеплей-фичи и инфраструктурные улучшения после аудита.

Покрыто: локализация системного промпта, UTC-хелпер, PRAGMA SQLite,
групповые счётчики, варианты ответа (свайпы), контекст-индикатор,
параметры сэмплинга, плейсхолдеры {{char}}/{{user}}, карточки
персонажей (JSON/PNG), cache-busting статики и бэкапы новыми полями.
"""
import io
import json
import os
import tempfile
import unittest
import zipfile
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from flask import Flask
from sqlalchemy import text

from config import Config
from models import Character, Chat, Message, SiteSettings, User, chat_message_count_map, db
from services.backup_service import create_backup, restore_backup
from services.character_card import CardError, dump_character_card, parse_character_card
from services.llm_service import active_variant_messages, build_messages, estimate_context_usage
from services.placeholders import apply_placeholders
from services.timeutils import iso_utc, to_storage, utcnow
from tests.base import AppTestCase


def sse_events(response):
    events = []
    for line in response.get_data(as_text=True).splitlines():
        if line.startswith('data: '):
            payload = line[6:]
            if payload != '[DONE]':
                events.append(json.loads(payload))
    return events


class TimeutilsTests(unittest.TestCase):
    def test_utcnow_is_naive_utc(self):
        now = utcnow()
        self.assertIsNone(now.tzinfo)
        delta = datetime.now(timezone.utc).replace(tzinfo=None) - now
        self.assertLess(abs(delta.total_seconds()), 5)

    def test_to_storage_converts_aware_to_naive_utc(self):
        aware = datetime(2026, 1, 1, 15, 0, tzinfo=timezone(timedelta(hours=3)))
        self.assertEqual(to_storage(aware), datetime(2026, 1, 1, 12, 0))
        naive = datetime(2026, 1, 1, 12, 0)
        self.assertEqual(to_storage(naive), naive)

    def test_iso_utc_marks_zone(self):
        self.assertEqual(iso_utc(datetime(2026, 1, 1, 12, 0)), '2026-01-01T12:00:00+00:00')
        self.assertEqual(iso_utc(None), '')


class SqlitePragmaTests(AppTestCase):
    def test_main_database_uses_wal_and_busy_timeout(self):
        with self.app.app_context():
            journal = db.session.execute(text('PRAGMA journal_mode')).scalar()
            busy = db.session.execute(text('PRAGMA busy_timeout')).scalar()
            fk = db.session.execute(text('PRAGMA foreign_keys')).scalar()
            self.assertEqual(str(journal).lower(), 'wal')
            self.assertGreaterEqual(busy, 15000)
            self.assertEqual(fk, 1)


class SchemaIndexTests(AppTestCase):
    def test_query_indexes_exist(self):
        expected = {
            'messages': {'ix_messages_chat_created', 'ix_messages_variant_of'},
            'chats': {'ix_chats_user_character_updated'},
            'characters': {'ix_characters_creator_private_created'},
            'bans': {'ix_bans_user_id', 'ix_bans_banned_ip'},
            'activity_logs': {'ix_activity_logs_created_at', 'ix_activity_logs_category_level'},
        }
        with self.app.app_context():
            from sqlalchemy import inspect
            inspector = inspect(db.engine)
            for table, names in expected.items():
                found = {idx['name'] for idx in inspector.get_indexes(table)}
                self.assertTrue(names <= found, f'{table}: {names - found}')


class GroupedCountTests(AppTestCase):
    def test_chat_message_count_map_groups(self):
        uid = self.make_user('alice')
        cid = self.make_character(uid)
        first = self.make_chat(uid, cid)
        second = self.make_chat(uid, cid)
        self.add_message(first, 'user', 'one')
        self.add_message(first, 'assistant', 'two')
        with self.app.app_context():
            counts = chat_message_count_map([first, second])
            self.assertEqual(counts, {first: 2})

    def test_sidebar_uses_grouped_counts(self):
        uid = self.make_user('alice')
        cid = self.make_character(uid)
        chat_id = self.make_chat(uid, cid)
        self.add_message(chat_id, 'user', 'hello')
        self.login('alice')
        html = self.client.get(f'/chat/character/{cid}').get_data(as_text=True)
        self.assertIn('1 сообщение', html)


class UtcSerializationTests(AppTestCase):
    def test_api_dates_include_utc_offset(self):
        uid = self.make_user('alice')
        cid = self.make_character(uid)
        chat_id = self.make_chat(uid, cid)
        self.add_message(chat_id, 'user', 'hello')
        self.login('alice')
        messages = self.client.get(f'/chat/messages/{chat_id}').get_json()
        self.assertTrue(messages[0]['created_at'].endswith('+00:00'))
        chats = self.client.get(f'/chat/search_chats/{cid}').get_json()
        self.assertTrue(chats[0]['updated_at'].endswith('+00:00'))


class PromptLocalizationTests(AppTestCase):
    def setUp(self):
        super().setUp()
        self.uid = self.make_user('alice')
        self.cid = self.make_character(self.uid, name='Hero', first_message='Hello there')
        self.chat_id = self.make_chat(self.uid, self.cid)
        with self.app.app_context():
            char = db.session.get(Character, self.cid)
            char.behavior = 'Brave knight.'
            char.appearance = 'Tall.'
            db.session.get(User, self.uid).personalization = 'Be brief.'
            db.session.commit()

    def _build(self, lang):
        with self.app.app_context():
            chat = db.session.get(Chat, self.chat_id)
            user = db.session.get(User, self.uid)
            char = db.session.get(Character, self.cid)
            return build_messages(chat, user, char, SiteSettings.get_settings(), lang=lang)

    def test_english_prompt_has_no_russian_sentences(self):
        messages, _ = self._build('en')
        system = messages[0]['content']
        self.assertIn('You are playing the character named Hero.', system)
        self.assertIn('Your appearance: Tall.', system)
        self.assertIn("The interlocutor's name:", system)
        self.assertNotIn('Ты играешь', system)
        self.assertNotIn('Твоя внешность', system)

    def test_russian_prompt_stays_russian(self):
        messages, _ = self._build('ru')
        system = messages[0]['content']
        self.assertIn('Ты играешь роль персонажа по имени Hero.', system)
        self.assertIn('Твоя внешность: Tall.', system)

    def test_reply_language_hint_present(self):
        messages, _ = self._build('en')
        self.assertIn('Always reply in the same language', messages[0]['content'])

    def test_placeholders_are_filled_in_prompt(self):
        with self.app.app_context():
            char = db.session.get(Character, self.cid)
            char.behavior = 'You are {{char}}, talking to {{user}}.'
            db.session.commit()
        messages, _ = self._build('en')
        self.assertIn('You are Hero, talking to alice.', messages[0]['content'])
        self.assertNotIn('{{char}}', messages[0]['content'])


class ChatTitleLocalizationTests(AppTestCase):
    def setUp(self):
        super().setUp()
        self.uid = self.make_user('alice')
        self.cid = self.make_character(self.uid, first_message='Hi')
        self.chat_id = self.make_chat(self.uid, self.cid)
        self.set_model()
        self.login('alice')

    def test_title_prompt_language_matches_user_locale(self):
        with self.app.app_context():
            from services.llm_service import generate_chat_title
            captured = {}

            class Resp:
                status_code = 200

                def json(self):
                    return {'choices': [{'message': {'content': 'New Title'}}]}

            def fake_post(url, json=None, timeout=None, **kwargs):
                captured['messages'] = json['messages']
                return Resp()

            with patch('services.llm_service.requests.post', side_effect=fake_post):
                title = generate_chat_title('user text', 'bot text', 'mock', lang='en')
            self.assertEqual(title, 'New Title')
            self.assertIn('title generator', captured['messages'][0]['content'])
            self.assertNotIn('Ты генератор названий', captured['messages'][0]['content'])


class VariantSwipeTests(AppTestCase):
    def setUp(self):
        super().setUp()
        self.uid = self.make_user('alice')
        self.cid = self.make_character(self.uid, first_message='Привет!')
        self.chat_id = self.make_chat(self.uid, self.cid)
        self.set_model()
        self.login('alice')
        self.client.post(f'/chat/send/{self.chat_id}', json={'message': 'Расскажи'})

    def _generate(self, text):
        def fake_stream(*args, **kwargs):
            yield text

        with patch('routes.chat.stream_chat_completion', fake_stream), \
             patch('routes.chat.generate_chat_title', return_value=''):
            return sse_events(self.client.get(f'/chat/generate/{self.chat_id}', buffered=True))

    def test_regeneration_creates_variant_and_keeps_old(self):
        first = self._generate('Ответ 1')
        base_id = [e for e in first if e.get('done')][0]['message_id']

        response = self.client.post(f'/chat/regenerate/{self.chat_id}').json
        self.assertEqual(response['variant_base_id'], base_id)

        second = self._generate('Ответ 2')
        done = [e for e in second if e.get('done')][0]
        self.assertEqual(done['variant'], {'base_id': base_id, 'message_id': done['message_id'],
                                           'count': 2, 'index': 2})

        with self.app.app_context():
            ids = {m.id for m in Message.query.filter_by(chat_id=self.chat_id)}
            self.assertIn(base_id, ids, 'старый вариант не должен удаляться')
            variants = Message.query.filter_by(chat_id=self.chat_id, variant_of=base_id).all()
            self.assertEqual(len(variants), 1)
            self.assertEqual(variants[0].content, 'Ответ 2')

    def test_page_shows_switcher_and_active_variant_only(self):
        self._generate('Ответ 1')
        self.client.post(f'/chat/regenerate/{self.chat_id}')
        self._generate('Ответ 2')

        html = self.client.get(f'/chat/character/{self.cid}').get_data(as_text=True)
        self.assertIn('variant-switcher', html)
        self.assertIn('2/2', html)
        self.assertIn('Ответ 2', html)
        self.assertNotIn('Ответ 1', html)

    def test_switch_variant_changes_active_and_returns_to_latest(self):
        self._generate('Ответ 1')
        self.client.post(f'/chat/regenerate/{self.chat_id}')
        self._generate('Ответ 2')
        with self.app.app_context():
            ids = sorted(m.id for m in Message.query.filter_by(
                chat_id=self.chat_id, role='assistant'))
        response = self.client.post(f'/chat/message/{ids[0]}/variant').json
        self.assertEqual(response['variant'], {'base_id': ids[0], 'count': 2, 'index': 1})
        html = self.client.get(f'/chat/character/{self.cid}').get_data(as_text=True)
        self.assertIn('Ответ 1', html)
        self.assertIn('1/2', html)

        response = self.client.post(f'/chat/message/{ids[1]}/variant').json
        self.assertEqual(response['variant']['index'], 2)
        html = self.client.get(f'/chat/character/{self.cid}').get_data(as_text=True)
        self.assertIn('Ответ 2', html)

    def test_regenerate_button_only_on_last_answer(self):
        self._generate('Ответ 1')
        html = self.client.get(f'/chat/character/{self.cid}').get_data(as_text=True)
        self.assertEqual(html.count('msg-action-regen'), 1)

        self.add_message(self.chat_id, 'user', 'ещё')
        html = self.client.get(f'/chat/character/{self.cid}').get_data(as_text=True)
        # Последнее сообщение — реплика игрока: регенерировать нечего.
        self.assertEqual(html.count('msg-action-regen'), 0)

        self._generate('Ответ 2')
        html = self.client.get(f'/chat/character/{self.cid}').get_data(as_text=True)
        self.assertEqual(html.count('msg-action-regen'), 1)

    def test_switch_rejects_non_last_turns(self):
        self._generate('Ответ 1')
        with self.app.app_context():
            base = Message.query.filter_by(chat_id=self.chat_id, role='assistant').first()
        self.add_message(self.chat_id, 'user', 'ещё')
        self.assertEqual(
            self.client.post(f'/chat/message/{base.id}/variant').status_code, 400)

    def test_swipe_available_immediately_after_generation(self):
        self._generate('Ответ 1')
        self.client.post(f'/chat/regenerate/{self.chat_id}')
        events = self._generate('Ответ 2')
        done = [e for e in events if e.get('done')][0]
        self.assertIsNotNone(done['variant'])
        self.assertEqual(done['variant']['count'], 2)

    def test_context_contains_only_active_variant(self):
        self._generate('Ответ 1')
        self.client.post(f'/chat/regenerate/{self.chat_id}')
        self._generate('Ответ 2')
        # Новая реплика игрока: иначе хвостовой ответ бота убирается
        # fix_role_alternation (генерация всегда идёт ПОСЛЕ реплики).
        self.add_message(self.chat_id, 'user', 'дальше')
        with self.app.app_context():
            char = db.session.get(Character, self.cid)
            chat = db.session.get(Chat, self.chat_id)
            messages, _ = build_messages(chat, db.session.get(User, self.uid), char,
                                         SiteSettings.get_settings(), lang='ru')
        contents = [m['content'] for m in messages]
        self.assertIn('Ответ 2', contents)
        self.assertNotIn('Ответ 1', contents)


class ContextMeterTests(AppTestCase):
    def setUp(self):
        super().setUp()
        self.uid = self.make_user('alice')
        self.cid = self.make_character(self.uid)
        self.chat_id = self.make_chat(self.uid, self.cid)
        self.login('alice')

    def test_context_endpoint_reports_usage(self):
        self.add_message(self.chat_id, 'user', 'hello')
        self.add_message(self.chat_id, 'assistant', 'hi')
        data = self.client.get(f'/chat/context/{self.chat_id}').get_json()
        for key in ('used', 'context_size', 'history_tokens', 'system_tokens', 'percent', 'left'):
            self.assertIn(key, data)
        self.assertLessEqual(data['used'], data['context_size'])
        self.assertGreater(data['history_tokens'], 0)

    def test_history_tokens_respect_response_reserve(self):
        with self.app.app_context():
            s = SiteSettings.get_settings()
            s.context_size = 300
            s.max_response_tokens = 256
            db.session.commit()
        self.add_message(self.chat_id, 'user', 'x' * 4000)  # ~2000 токенов
        with self.app.app_context():
            usage = estimate_context_usage(db.session.get(Chat, self.chat_id),
                                           db.session.get(Character, self.cid),
                                           SiteSettings.get_settings())
        # Бюджет истории = context_size - reserve - system <= 0, поэтому
        # в расчёт не попадает ни одно сообщение.
        self.assertEqual(usage['history_tokens'], 0, 'история сверх бюджета не учитывается')
        self.assertGreater(usage['system_tokens'], usage['context_size'] - usage['max_response_tokens'])

    def test_long_russian_history_costs_more_than_english(self):
        """Та же длина текста: кириллица занимает больше токенов, чем латиница."""
        self.add_message(self.chat_id, 'user', 'я' * 3000)
        with self.app.app_context():
            ru_used = estimate_context_usage(
                db.session.get(Chat, self.chat_id),
                db.session.get(Character, self.cid),
                SiteSettings.get_settings())['history_tokens']
            Message.query.filter_by(chat_id=self.chat_id).delete()
            db.session.commit()
        self.add_message(self.chat_id, 'user', 'a' * 3000)
        with self.app.app_context():
            en_used = estimate_context_usage(
                db.session.get(Chat, self.chat_id),
                db.session.get(Character, self.cid),
                SiteSettings.get_settings())['history_tokens']
        self.assertGreater(ru_used, en_used)
        self.assertGreater(en_used, 0)


class ExactUsageTests(AppTestCase):
    """Фактические токены модели в индикаторе контекста (план, этап 5).

    usage потока сохраняется на ответе бота; /chat/context отдаёт поле
    exact, пока последнее сообщение — этот ответ. Правки и настройки,
    меняющие промпт, сбрасывают маркеры через invalidate_token_usage.
    """

    def setUp(self):
        super().setUp()
        self.uid = self.make_user('alice')
        self.cid = self.make_character(self.uid, first_message='Привет!')
        self.chat_id = self.make_chat(self.uid, self.cid)
        self.set_model()
        self.login('alice')

    def _generate(self, text='Ответ модели', prompt=400, completion=30):
        """Генерация с фейковым потоком; prompt=None — сервер не прислал usage."""

        def fake_stream(*args, **kwargs):
            sink = kwargs.get('usage_sink')
            if sink is not None and prompt is not None:
                sink['prompt_tokens'] = prompt
                sink['completion_tokens'] = completion
                sink['total_tokens'] = prompt + completion
            yield text

        with patch('routes.chat.stream_chat_completion', fake_stream), \
             patch('routes.chat.generate_chat_title', return_value=''):
            return sse_events(self.client.get(f'/chat/generate/{self.chat_id}', buffered=True))

    def _context(self):
        return self.client.get(f'/chat/context/{self.chat_id}').get_json()

    def _bot_message(self):
        with self.app.app_context():
            return Message.query.filter_by(
                chat_id=self.chat_id, role='assistant').order_by(Message.id.desc()).first()

    def test_generation_stores_usage_and_meter_shows_exact(self):
        self.client.post(f'/chat/send/{self.chat_id}', json={'message': 'Расскажи'})
        events = self._generate()
        self.assertTrue([e for e in events if e.get('done')])

        bot = self._bot_message()
        self.assertEqual(bot.prompt_tokens, 400)
        self.assertEqual(bot.completion_tokens, 30)

        data = self._context()
        self.assertIsNotNone(data['exact'])
        self.assertEqual(data['exact']['prompt_tokens'], 400)
        self.assertEqual(data['exact']['completion_tokens'], 30)
        self.assertEqual(data['exact']['used'], 430)
        # percent — от того значения, которое увидит игрок (точного).
        self.assertEqual(data['percent'], round(100 * 430 / data['context_size'], 1))

    def test_generation_without_usage_keeps_estimate(self):
        self.client.post(f'/chat/send/{self.chat_id}', json={'message': 'Расскажи'})
        self._generate(prompt=None)
        bot = self._bot_message()
        self.assertIsNone(bot.prompt_tokens)
        data = self._context()
        self.assertIsNone(data['exact'])
        self.assertGreater(data['used'], 0)

    def test_exact_requires_last_message_with_usage(self):
        self.add_message(self.chat_id, 'user', 'вопрос')
        self.add_message(self.chat_id, 'assistant', 'ответ',
                         prompt_tokens=500, completion_tokens=40)
        self.assertEqual(self._context()['exact']['used'], 540)

        # Новая реплика игрока: точных данных о ней ещё нет.
        self.add_message(self.chat_id, 'user', 'ещё вопрос')
        self.assertIsNone(self._context()['exact'])

        # Отменённая генерация не даёт точных токенов.
        self.add_message(self.chat_id, 'assistant', 'частичный',
                         is_cancelled=True, prompt_tokens=100, completion_tokens=5)
        self.assertIsNone(self._context()['exact'])

    def test_edit_message_clears_exact_markers(self):
        message_id = self.add_message(self.chat_id, 'assistant', 'старый ответ',
                                      prompt_tokens=500, completion_tokens=40)
        self.assertEqual(self._context()['exact']['used'], 540)

        response = self.client.post(f'/chat/message/{message_id}/edit',
                                    json={'content': 'отредактированный ответ'})
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(self._context()['exact'])
        self.assertIsNone(self._bot_message().prompt_tokens)

    def test_character_edit_clears_exact_markers(self):
        self.add_message(self.chat_id, 'assistant', 'ответ',
                         prompt_tokens=500, completion_tokens=40)
        response = self.client.post(f'/character/edit/{self.cid}', data={
            'name': 'Hero',
            'behavior': 'Теперь иначе себя ведёт',
        })
        self.assertEqual(response.status_code, 302)
        self.assertIsNone(self._context()['exact'])
        self.assertIsNone(self._bot_message().prompt_tokens)

    def test_user_settings_clear_exact_markers(self):
        self.add_message(self.chat_id, 'assistant', 'ответ',
                         prompt_tokens=500, completion_tokens=40)
        response = self.client.post('/settings/update',
                                    json={'field': 'personalization', 'value': 'Любит чай'})
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(self._context()['exact'])

        # Смена темы к промпту не относится — маркеры живут (нужна новая генерация).
        self.add_message(self.chat_id, 'assistant', 'ещё ответ',
                         prompt_tokens=600, completion_tokens=50)
        response = self.client.post('/settings/update',
                                    json={'field': 'theme', 'value': 'light'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self._context()['exact']['used'], 650)

    def test_admin_global_prompt_change_clears_markers_everywhere(self):
        self.add_message(self.chat_id, 'assistant', 'ответ',
                         prompt_tokens=500, completion_tokens=40)
        self.make_user('root', is_admin=True)
        self.login('root')
        with self.app.app_context():
            current_prompt = SiteSettings.get_settings().global_system_prompt or ''

        def post_settings(**overrides):
            data = {
                'site_name': 'Site', 'lm_studio_host': '127.0.0.1', 'lm_studio_port': '1234',
                'rp_model': 'mock', 'vision_model': '', 'context_size': '8000',
                'max_response_tokens': '2048', 'global_system_prompt': current_prompt,
            }
            data.update(overrides)
            with patch('routes.admin.get_available_models', return_value=[]):
                return self.client.post('/admin/settings', data=data)

        # Не относящиеся к промпту настройки маркеры не трогают.
        # /login при активной сессии — no-op, а _load_chat не даёт админу
        # чужой чат: перед входом админа выходим из-под alice.
        self.client.post('/auth/logout')
        self.login('root')
        self.assertEqual(post_settings(context_size='9000').status_code, 302)
        with self.app.app_context():
            self.assertEqual(SiteSettings.get_settings().context_size, 9000)
        self.client.post('/auth/logout')
        self.login('alice')
        self.assertEqual(self._context()['exact']['used'], 540)

        # Глобальный системный промпт — другой системный запрос.
        self.client.post('/auth/logout')
        self.login('root')
        self.assertEqual(
            post_settings(global_system_prompt='Совсем другой промпт').status_code, 302)
        self.client.post('/auth/logout')
        self.login('alice')
        self.assertIsNone(self._context()['exact'])
        self.assertIsNone(self._bot_message().prompt_tokens)

    def test_switch_variant_uses_that_variant_own_usage(self):
        self.client.post(f'/chat/send/{self.chat_id}', json={'message': 'Расскажи'})
        self._generate(prompt=400, completion=30)  # вариант 1
        self.client.post(f'/chat/regenerate/{self.chat_id}')
        self._generate(prompt=410, completion=50)  # вариант 2
        self.assertEqual(self._context()['exact']['used'], 460)

        with self.app.app_context():
            variant_ids = sorted(m.id for m in Message.query.filter_by(
                chat_id=self.chat_id, role='assistant'))
        self.assertEqual(len(variant_ids), 2)
        self.client.post(f'/chat/message/{variant_ids[0]}/variant')
        self.assertEqual(self._context()['exact']['used'], 430)


class SamplingSettingsTests(AppTestCase):
    def setUp(self):
        super().setUp()
        self.make_user('admin', is_admin=True)
        self.login('admin')

    def test_admin_saves_temperature_and_top_p(self):
        with patch('routes.admin.get_available_models', return_value=[]):
            response = self.client.post('/admin/settings', data={
                'site_name': 'Site', 'lm_studio_host': '127.0.0.1', 'lm_studio_port': '1234',
                'rp_model': '', 'vision_model': '', 'global_system_prompt': '',
                'context_size': '8000', 'max_response_tokens': '2048',
                'temperature': '0.65', 'top_p': '0.9',
            })
            self.assertEqual(response.status_code, 302)
        with self.app.app_context():
            s = SiteSettings.get_settings()
            self.assertAlmostEqual(s.temperature, 0.65)
            self.assertAlmostEqual(s.top_p, 0.9)

    def test_empty_top_p_keeps_previous_value(self):
        with self.app.app_context():
            s = SiteSettings.get_settings()
            s.top_p = 0.9
            db.session.commit()
        with patch('routes.admin.get_available_models', return_value=[]):
            self.client.post('/admin/settings', data={
                'site_name': 'Site', 'lm_studio_host': '127.0.0.1', 'lm_studio_port': '1234',
                'rp_model': '', 'vision_model': '', 'global_system_prompt': '',
                'context_size': '8000', 'max_response_tokens': '2048',
                'temperature': '0.8', 'top_p': '',
            })
        with self.app.app_context():
            self.assertAlmostEqual(SiteSettings.get_settings().top_p, 0.9)

    def test_sampling_params_are_sent_to_llm(self):
        with self.app.app_context():
            s = SiteSettings.get_settings()
            s.temperature = 0.5
            s.top_p = 0.95
            db.session.commit()
            captured = {}

            class Resp:
                status_code = 200

                def iter_lines(self):
                    return iter([b'data: [DONE]'])

            def fake_post(url, json=None, **kwargs):
                captured['payload'] = json
                return Resp()

            with patch('services.llm_service.requests.post', side_effect=fake_post):
                from services.llm_service import stream_chat_completion
                list(stream_chat_completion(
                    [{'role': 'user', 'content': 'hi'}], 'mock',
                    temperature=s.temperature, top_p=s.top_p))
            self.assertEqual(captured['payload']['temperature'], 0.5)
            self.assertEqual(captured['payload']['top_p'], 0.95)


class PlaceholderTests(unittest.TestCase):
    def test_both_placeholders_and_case(self):
        self.assertEqual(apply_placeholders('{{char}} и {{ user }}', 'Алиса', 'Боб'), 'Алиса и Боб')
        self.assertEqual(apply_placeholders('{{CHAR}}', 'Алиса', 'Боб'), 'Алиса')
        self.assertEqual(apply_placeholders(None, 'А', 'Б'), '')
        self.assertEqual(apply_placeholders('no placeholders', 'А', 'Б'), 'no placeholders')


class CharacterCardTests(AppTestCase):
    def setUp(self):
        super().setUp()
        self.uid = self.make_user('alice')
        self.cid = self.make_character(self.uid, name='Алиса', first_message='Привет, {{user}}!')
        with self.app.app_context():
            char = db.session.get(Character, self.cid)
            char.behavior = 'Ты {{char}}.'
            char.appearance = 'Рыжая'
            db.session.commit()
        self.login('alice')

    def test_export_json_card(self):
        response = self.client.get(f'/character/export/{self.cid}')
        self.assertEqual(response.status_code, 200)
        disposition = response.headers['Content-Disposition']
        self.assertIn('attachment', disposition)
        # Кириллица в имени: ASCII-транслит + RFC 5987 filename*.
        self.assertIn('Alisa.card.json', disposition)
        self.assertIn("filename*=UTF-8''%D0%90%D0%BB%D0%B8%D1%81%D0%B0.card.json", disposition)
        card = json.loads(response.get_data(as_text=True))
        self.assertEqual(card['name'], 'Алиса')
        self.assertEqual(card['personality'], 'Ты {{char}}.')
        self.assertEqual(card['first_mes'], 'Привет, {{user}}!')
        self.assertEqual(card['creator_notes'], 'Экспортировано из botyaraRP')

    def test_export_png_card_roundtrip(self):
        response = self.client.get(f'/character/export/{self.cid}/tavern.png')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.mimetype, 'image/png')
        parsed = parse_character_card(response.get_data(), 'card.png')
        self.assertEqual(parsed['name'], 'Алиса')
        self.assertEqual(parsed['behavior'], 'Ты {{char}}.')

    def test_import_json_creates_character(self):
        with self.app.app_context():
            payload = dump_character_card(db.session.get(Character, self.cid)).encode()
        response = self.client.post('/character/import', data={
            'card': (io.BytesIO(payload), 'card.json'),
        }, content_type='multipart/form-data')
        data = response.get_json()
        self.assertEqual(response.status_code, 200, data)
        with self.app.app_context():
            imported = db.session.get(Character, data['character_id'])
            self.assertEqual(imported.name, 'Алиса')
            self.assertEqual(imported.behavior, 'Ты {{char}}.')
            self.assertEqual(imported.creator_id, self.uid)
        # Импорт сразу начинает чат: приветствие видно, а не пустой экран.
        self.assertIn('chat_id', data)
        html = self.client.get(data['redirect']).get_data(as_text=True)
        self.assertIn('Привет, alice!', html)

    def test_import_rejects_broken_files(self):
        response = self.client.post('/character/import', data={
            'card': (io.BytesIO(b'{broken'), 'card.json'),
        }, content_type='multipart/form-data')
        self.assertEqual(response.status_code, 400)
        self.assertIn('Не удалось прочитать', response.get_json()['error'])

    def test_private_card_hidden_from_strangers(self):
        other = self.make_user('bob')
        with self.app.app_context():
            db.session.get(Character, self.cid).is_private = True
            db.session.commit()
        self.client = self.app.test_client()
        self.login('bob')
        self.assertEqual(self.client.get(f'/character/export/{self.cid}').status_code, 403)
        self.assertEqual(self.client.get(f'/character/export/{self.cid}/tavern.png').status_code, 403)
        self.assertIsNotNone(other)

    def test_greeting_placeholders_are_filled(self):
        response = self.client.post(f'/chat/create/{self.cid}')
        chat_id = response.get_json()['chat_id']
        with self.app.app_context():
            greeting = Message.query.filter_by(chat_id=chat_id, is_greeting=True).one()
            self.assertEqual(greeting.content, 'Привет, alice!')


class EmptyChatStateTests(AppTestCase):
    def test_no_chat_shows_start_button_instead_of_input(self):
        uid = self.make_user('alice')
        cid = self.make_character(uid, first_message='Привет!')
        html = self.client.get(f'/chat/character/{cid}')
        # До входа — редирект; логинимся и проверяем страницу.
        self.login('alice')
        html = self.client.get(f'/chat/character/{cid}').get_data(as_text=True)
        self.assertIn('id="start-chat-btn"', html)
        self.assertNotIn('id="chat-input"', html)
        self.assertNotIn('id="context-meter"', html)

        response = self.client.post(f'/chat/start/{cid}')
        self.assertEqual(response.status_code, 302)
        chat_html = self.client.get(f'/chat/character/{cid}').get_data(as_text=True)
        self.assertIn('id="chat-input"', chat_html)
        self.assertNotIn('id="start-chat-btn"', chat_html)


class StaticCacheBustingTests(AppTestCase):
    def test_static_urls_have_content_hash(self):
        uid = self.make_user('alice')
        self.login('alice')
        html = self.client.get('/').get_data(as_text=True)
        self.assertIn('/static/css/tokens.css?v=', html)
        self.assertIn('/static/js/main.js?v=', html)
        from app import make_static_url
        helper = make_static_url(self.app)
        with self.app.test_request_context('/'):
            first = helper('css/base.css')
            self.assertRegex(first, r'\?v=[0-9a-f]{8}$')
            self.assertEqual(first, helper('css/base.css'), 'кеш не меняет URL без правок')
        self.assertIsNotNone(uid)

    def test_chat_script_is_external(self):
        uid = self.make_user('alice')
        cid = self.make_character(uid)
        chat_id = self.make_chat(uid, cid)
        self.login('alice')
        html = self.client.get(f'/chat/character/{cid}?chat_id={chat_id}').get_data(as_text=True)
        scripts = ['chat-api.js', 'chat-render.js', 'chat-generation.js', 'chat.js']
        positions = [html.index('/static/js/' + name + '?v=') for name in scripts]
        self.assertEqual(positions, sorted(positions))
        self.assertNotIn('function startGeneration', html)
        self.assertIn(f'data-character-id="{cid}"', html)
        self.assertIn(f'data-active-chat-id="{chat_id}"', html)


class ChatJsSyntaxTests(unittest.TestCase):
    def test_chat_js_has_no_jinja_and_parses(self):
        import shutil
        import subprocess
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for name in ('chat.js', 'chat-api.js', 'chat-render.js', 'chat-generation.js'):
            with self.subTest(script=name):
                path = os.path.join(root, 'static', 'js', name)
                with open(path, encoding='utf-8') as f:
                    content = f.read()
                self.assertNotIn('{{', content)
                self.assertNotIn('{%', content)
                if shutil.which('node'):
                    result = subprocess.run(['node', '--check', path], capture_output=True, text=True)
                    self.assertEqual(result.returncode, 0, result.stderr)



class BackupExtendedTests(AppTestCase):
    def test_variants_and_sampling_roundtrip(self):
        uid = self.make_user('alice')
        cid = self.make_character(uid)
        chat_id = self.make_chat(uid, cid)
        with self.app.app_context():
            s = SiteSettings.get_settings()
            s.temperature = 0.42
            s.top_p = 0.75
            base = Message(chat_id=chat_id, role='assistant', content='base')
            db.session.add(base)
            db.session.flush()
            db.session.add(Message(chat_id=chat_id, role='assistant', content='variant',
                                   variant_of=base.id))
            db.session.commit()

            path = create_backup(self.app.config['UPLOAD_FOLDER'],
                                 os.path.join(self.tempdir.name, 'test.db'))
            Message.query.delete()
            db.session.commit()

            ok, message, _ = restore_backup(path, self.app.config['UPLOAD_FOLDER'])
            self.assertTrue(ok, message)
            restored = Message.query.filter_by(content='variant').one()
            base_restored = Message.query.filter_by(content='base').one()
            self.assertEqual(restored.variant_of, base_restored.id)
            self.assertAlmostEqual(SiteSettings.get_settings().temperature, 0.42)
            self.assertAlmostEqual(SiteSettings.get_settings().top_p, 0.75)

    def test_backup_export_uses_zoned_iso(self):
        self.make_user('alice')
        with self.app.app_context():
            path = create_backup(self.app.config['UPLOAD_FOLDER'],
                                 os.path.join(self.tempdir.name, 'test.db'))
            with zipfile.ZipFile(path) as archive:
                data = json.loads(archive.read('backup.json'))
        self.assertTrue(data['created_at'].endswith('+00:00'))
        self.assertTrue(data['users'][0]['created_at'].endswith('+00:00'))


if __name__ == '__main__':
    unittest.main()

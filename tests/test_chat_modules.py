"""Контракты выделенных правил доступа и группировки истории чата."""
from types import SimpleNamespace

from flask_login import login_user

from models import Character, User, db
from services.chat_access import ChatAccessError, _load_chat, _load_message
from services.chat_history import _variant_group_of_last
from tests.base import AppTestCase


class ChatAccessModuleTests(AppTestCase):
    def setUp(self):
        super().setUp()
        self.owner = self.make_user('owner')
        self.other = self.make_user('other')
        self.character = self.make_character(self.owner)
        self.chat = self.make_chat(self.other, self.character)
        self.message = self.add_message(self.chat, 'user', 'Hello')

    def test_access_checks_ownership_and_private_character(self):
        with self.app.test_request_context('/'):
            login_user(db.session.get(User, self.other))
            self.assertEqual(_load_chat(self.chat).id, self.chat)
            self.assertEqual(_load_message(self.message)[1].id, self.chat)
            db.session.get(Character, self.character).is_private = True
            db.session.commit()
            for load, item_id in ((_load_chat, self.chat), (_load_message, self.message)):
                with self.subTest(loader=load.__name__), self.assertRaises(ChatAccessError) as error:
                    load(item_id)
                self.assertEqual(error.exception.code, 403)
        with self.app.test_request_context('/'):
            login_user(db.session.get(User, self.owner))
            with self.assertRaises(ChatAccessError) as error:
                _load_chat(self.chat)
            self.assertEqual(error.exception.code, 404)
            with self.assertRaises(ChatAccessError) as error:
                _load_message(self.message)
            self.assertEqual(error.exception.code, 403)

    def test_missing_chat_and_message(self):
        with self.app.test_request_context('/'):
            login_user(db.session.get(User, self.owner))
            for load in (_load_chat, _load_message):
                with self.subTest(loader=load.__name__), self.assertRaises(ChatAccessError) as error:
                    load(999999)
                self.assertEqual(error.exception.code, 404)


class ChatHistoryModuleTests(AppTestCase):
    def test_variant_group_requires_user_turn_and_stable_id_order(self):
        def message(id, role, variant_of=None):
            return SimpleNamespace(id=id, role=role, variant_of=variant_of)

        greeting = message(1, 'assistant')
        user = message(2, 'user')
        base = message(3, 'assistant')
        variant = message(4, 'assistant', variant_of=3)
        self.assertIsNone(_variant_group_of_last([]))
        self.assertIsNone(_variant_group_of_last([greeting]))
        self.assertIsNone(_variant_group_of_last([greeting, user]))
        base_id, variants = _variant_group_of_last([greeting, user, variant, base])
        self.assertEqual(base_id, 3)
        self.assertEqual([m.id for m in variants], [3, 4])

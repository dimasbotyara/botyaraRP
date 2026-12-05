"""Серверная разметка ошибок авторизации."""
from html.parser import HTMLParser

from tests.base import AppTestCase


class Inputs(HTMLParser):
    def __init__(self):
        super().__init__()
        self.inputs = {}
        self.ids = set()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if 'id' in attrs:
            self.ids.add(attrs['id'])
        if tag == 'input' and attrs.get('id') in ('username', 'password'):
            self.inputs[attrs['id']] = attrs


class AuthAccessibilityTests(AppTestCase):
    def test_validation_errors_are_connected_to_inputs(self):
        for path in ('/auth/login', '/auth/register'):
            with self.subTest(path=path):
                response = self.client.post(path, data={'username': '', 'password': ''})
                parser = Inputs()
                parser.feed(response.get_data(as_text=True))
                for field in ('username', 'password'):
                    self.assertEqual(parser.inputs[field].get('aria-invalid'), 'true')
                    self.assertEqual(parser.inputs[field].get('aria-describedby'), field + '-errors')
                    self.assertIn(field + '-errors', parser.ids)

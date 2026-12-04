"""Автогенерация .env с секретным ключом (config.ensure_env_file)."""
import os
import re
import stat
import tempfile
import unittest

from config import ensure_env_file


class EnsureEnvFileTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        self.env_path = os.path.join(self.tempdir.name, '.env')
        self.example_path = os.path.join(self.tempdir.name, '.env.example')

    def read(self):
        with open(self.env_path, encoding='utf-8') as f:
            return f.read()

    def test_creates_env_from_example_with_key(self):
        with open(self.example_path, 'w', encoding='utf-8') as f:
            f.write('# пример\nSECRET_KEY=\nPORT=5100\n')
        ensure_env_file(self.env_path, self.example_path)
        content = self.read()
        self.assertRegex(content, re.compile(r'^SECRET_KEY=[0-9a-f]{64}$', re.M))
        self.assertIn('PORT=5100', content)
        self.assertIn('# пример', content)

    def test_creates_env_without_example(self):
        ensure_env_file(self.env_path, self.example_path)
        self.assertRegex(self.read(), re.compile(r'^SECRET_KEY=[0-9a-f]{64}$', re.M))

    def test_fills_empty_key_and_keeps_other_values(self):
        with open(self.env_path, 'w', encoding='utf-8') as f:
            f.write('HOST=0.0.0.0\nSECRET_KEY=\nPORT=7777\n')
        ensure_env_file(self.env_path, self.example_path)
        content = self.read()
        self.assertRegex(content, re.compile(r'^SECRET_KEY=[0-9a-f]{64}$', re.M))
        self.assertIn('HOST=0.0.0.0', content)
        self.assertIn('PORT=7777', content)

    def test_appends_key_when_missing(self):
        with open(self.env_path, 'w', encoding='utf-8') as f:
            f.write('PORT=7777\n')
        ensure_env_file(self.env_path, self.example_path)
        content = self.read()
        self.assertIn('PORT=7777', content)
        self.assertRegex(content, re.compile(r'^SECRET_KEY=[0-9a-f]{64}$', re.M))

    def test_existing_key_untouched(self):
        original = 'SECRET_KEY=my-own-key\nPORT=7777\n'
        with open(self.env_path, 'w', encoding='utf-8') as f:
            f.write(original)
        ensure_env_file(self.env_path, self.example_path)
        self.assertEqual(self.read(), original)

    def test_quoted_empty_key_is_filled(self):
        with open(self.env_path, 'w', encoding='utf-8') as f:
            f.write('SECRET_KEY=""\n')
        ensure_env_file(self.env_path, self.example_path)
        self.assertRegex(self.read(), re.compile(r'^SECRET_KEY=[0-9a-f]{64}$', re.M))

    def test_file_permissions_are_private(self):
        ensure_env_file(self.env_path, self.example_path)
        mode = stat.S_IMODE(os.stat(self.env_path).st_mode)
        self.assertEqual(mode, 0o600)

    def test_generated_keys_are_unique(self):
        ensure_env_file(self.env_path, self.example_path)
        first = re.search(r'^SECRET_KEY=(.+)$', self.read(), re.M).group(1)
        os.unlink(self.env_path)
        ensure_env_file(self.env_path, self.example_path)
        second = re.search(r'^SECRET_KEY=(.+)$', self.read(), re.M).group(1)
        self.assertNotEqual(first, second)


if __name__ == '__main__':
    unittest.main()

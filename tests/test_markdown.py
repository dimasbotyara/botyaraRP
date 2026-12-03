"""Запуск JS-тестов markdown-рендерера через Node (если доступен)."""
import shutil
import subprocess
import unittest
from pathlib import Path


class MarkdownJsTests(unittest.TestCase):
    def test_markdown_renderer(self):
        node = shutil.which('node')
        if not node:
            self.skipTest('node недоступен — запустите tests/test_markdown.js вручную')
        script = Path(__file__).parent / 'test_markdown.js'
        result = subprocess.run([node, str(script)], capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0,
                         msg=result.stdout + '\n' + result.stderr)


if __name__ == '__main__':
    unittest.main()

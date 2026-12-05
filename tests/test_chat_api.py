"""Node-тесты контрактов сетевого слоя чата."""
import shutil
import subprocess
import unittest
from pathlib import Path


class ChatApiJsTests(unittest.TestCase):
    def test_chat_api_contracts(self):
        node = shutil.which('node')
        if not node:
            self.skipTest('node недоступен')
        script = Path(__file__).parent / 'test_chat_api.js'
        result = subprocess.run([node, str(script)], capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, msg=result.stdout + '\n' + result.stderr)

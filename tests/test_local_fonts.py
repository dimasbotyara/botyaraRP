"""Ensure the bundled font stylesheet remains usable without a CDN."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class LocalFontsTest(unittest.TestCase):
    def test_font_files_are_local_and_present(self):
        css = ROOT / 'static/fonts/fonts.css'
        content = css.read_text(encoding='utf-8')
        self.assertIn('Inter Variable', content)
        self.assertIn('JetBrains Mono Variable', content)
        self.assertIn('Manrope Variable', content)
        self.assertIn('Lora Variable', content)
        for family in ('manrope', 'lora'):
            for subset in ('latin', 'cyrillic'):
                self.assertIn(f'{family}-{subset}-wght-normal.woff2', content)
        self.assertIn('lora-cyrillic-wght-italic.woff2', content)
        urls = re.findall(r'url\(([^)]+)\)', content)
        self.assertTrue(urls)
        for url in urls:
            self.assertTrue(url.startswith('./files/'), url)
            self.assertTrue((css.parent / url).is_file(), url)
        # base.html подключает шрифты через static_url (cache-busting).
        self.assertIn("static_url('fonts/fonts.css')", (ROOT / 'templates/base.html').read_text())


if __name__ == '__main__':
    unittest.main()

"""Tests for fuzzy character discovery via the vendored botyaramatch library."""
import unittest
from types import SimpleNamespace

from services.search import rank_characters


def character(name, behavior="", appearance=""):
    return SimpleNamespace(name=name, behavior=behavior, appearance=appearance)


class CharacterFuzzySearchTests(unittest.TestCase):
    def test_fuzzy_search_handles_typos_and_russian_yo(self):
        chars = [character("Алиса"), character("Борис"), character("Ёлка")]
        self.assertEqual([item.name for item in rank_characters("Алисаа", chars)], ["Алиса"])
        self.assertEqual([item.name for item in rank_characters("елка", chars)], ["Ёлка"])

    def test_fuzzy_search_fixes_keyboard_layout_and_searches_descriptions(self):
        chars = [character("Алиса", behavior="говорит привет"), character("Борис")]
        self.assertEqual([item.name for item in rank_characters("fkbcf", chars)], ["Алиса"])
        self.assertEqual([item.name for item in rank_characters("говорит прривет", chars)], ["Алиса"])

    def test_blank_query_preserves_original_order_and_unrelated_query_returns_none(self):
        chars = [character("Первый"), character("Второй")]
        self.assertEqual(rank_characters("", chars), chars)
        self.assertEqual(rank_characters("zzzzzzzzzz", chars), [])


if __name__ == "__main__":
    unittest.main()

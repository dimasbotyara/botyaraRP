"""Плейсхолдеры карточек персонажей: ``{{char}}`` и ``{{user}}``.

Формат совместим с карточками SillyTavern/TavernAI: в описании,
приветствии и промпте можно писать ``{{char}}`` (имя персонажа) и
``{{user}}`` (отображаемое имя игрока). Подстановка выполняется:

- при создании чата — приветствие сохраняется уже с именами;
- при сборке системного промпта — behavior/appearance/personalization;
- при экспорте карточек — исходный текст с плейсхолдерами сохраняется
  как есть, поэтому привычки персонажа не теряются.
"""
import re

PLACEHOLDER_RE = re.compile(r'\{\{\s*(char|user)\s*\}\}', re.IGNORECASE)


def apply_placeholders(text, char_name='', user_name=''):
    """Заменяет ``{{char}}``/``{{user}}`` (регистр не важен).

    Неизвестное имя заменяется на пустую строку, а не на «{{user}}»:
    иначе модель увидела бы техническую разметку.
    """
    if not text:
        return text or ''
    names = {'char': char_name or '', 'user': user_name or ''}

    def replace(match):
        return names[match.group(1).lower()]

    return PLACEHOLDER_RE.sub(replace, text)


def has_placeholders(text):
    return bool(text and PLACEHOLDER_RE.search(text))

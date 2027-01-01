"""Экспорт и импорт карточек персонажей (план, этап 5).

Формат — совместимое подмножество карточек TavernAI/SillyTavern (V2):
JSON с полями ``name``, ``description``, ``personality``, ``first_mes``,
``mes_example`` и блоком ``data``. Такую карточку можно перенести между
сайтами botyaraRP и открыть в других клиентах; PNG-карточки читаются,
если в метаданных есть ``chara`` (base64 JSON), но экспортируем JSON.

Маппинг полей botyaraRP <-> Tavern:

    name           <-> name
    behavior       <-> personality
    appearance     <-> description
    first_message  <-> first_mes
"""
import base64
import binascii
import io
import json

from i18n import t

CARD_FORMAT = 'tavern-v2'
MAX_IMPORT_BYTES = 2 * 1024 * 1024


class CardError(ValueError):
    """Понятная ошибка чтения карточки — показывается пользователю."""


_TRANSLIT = {
    'а': 'a', 'б': 'b', 'в': 'v', 'г': 'g', 'д': 'd', 'е': 'e', 'ё': 'e',
    'ж': 'zh', 'з': 'z', 'и': 'i', 'й': 'y', 'к': 'k', 'л': 'l', 'м': 'm',
    'н': 'n', 'о': 'o', 'п': 'p', 'р': 'r', 'с': 's', 'т': 't', 'у': 'u',
    'ф': 'f', 'х': 'kh', 'ц': 'ts', 'ч': 'ch', 'ш': 'sh', 'щ': 'shch',
    'ъ': '', 'ы': 'y', 'ь': '', 'э': 'e', 'ю': 'yu', 'я': 'ya',
}


def transliterate_ascii(name):
    """ASCII-имя файла из произвольного: «Алиса» → «Alisa».

    Нужно для заголовка Content-Disposition: по HTTP он latin-1, поэтому
    имя в filename должно быть ASCII, а настоящее — в filename*.
    """
    out = []
    for ch in name or '':
        lower = ch.lower()
        mapped = _TRANSLIT.get(lower)
        if mapped is not None:
            out.append(mapped.capitalize() if ch.isupper() and mapped else mapped)
        elif ch.isascii() and (ch.isalnum() or ch in ' -_'):
            out.append(ch)
        elif ch.isspace():
            out.append('_')
    # Схлопываем подчёркивания и обрезаем.
    return '_'.join(part for part in ''.join(out).split('_') if part).strip(' -')


def export_character_card(character):
    """Карточка персонажа как dict (JSON-совместимый, Tavern V2)."""
    return {
        'spec': CARD_FORMAT,
        'spec_version': '2.0',
        'name': character.name,
        'description': character.appearance or '',
        'personality': character.behavior or '',
        'first_mes': character.first_message or '',
        'mes_example': '',
        'creator_notes': t('card.export_notes'),
        'tags': (['private'] if character.is_private else []),
        # Исходные поля botyaraRP — чтобы импорт в botyaraRP был точным.
        'data': {
            'name': character.name,
            'description': character.appearance or '',
            'personality': character.behavior or '',
            'first_mes': character.first_message or '',
            'is_private': bool(character.is_private),
            'extensions': {'botyararp': {
                'appearance': character.appearance or '',
                'behavior': character.behavior or '',
                'first_message': character.first_message or '',
                'is_private': bool(character.is_private),
            }},
        },
    }


def dump_character_card(character):
    """Сериализует карточку в JSON-строку (UTF-8, с отступами)."""
    return json.dumps(export_character_card(character), ensure_ascii=False, indent=2, default=str)


def _from_dict(payload):
    """Приводит словарь карточки к полям Character (без записи в БД)."""
    data = payload.get('data') if isinstance(payload.get('data'), dict) else {}
    # extensions в чужих карточках бывает строкой/списком — раньше
    # .get('botyararp') ронял импорт в 500 вместо понятной ошибки/импорта.
    extensions = data.get('extensions')
    if not isinstance(extensions, dict):
        extensions = {}
    ext = extensions.get('botyararp')
    ext = ext if isinstance(ext, dict) else {}

    def pick(*values):
        for value in values:
            if isinstance(value, str) and value.strip():
                return value.strip()
        return ''

    name = pick(payload.get('name'), data.get('name'))
    if not name:
        raise CardError(t('error.card_no_name'))
    fields = {
        'name': name[:100],
        'behavior': pick(ext.get('behavior'), payload.get('personality'),
                         data.get('personality'))[:10000],
        'appearance': pick(ext.get('appearance'), payload.get('description'),
                           data.get('description'))[:5000],
        'first_message': pick(ext.get('first_message'), payload.get('first_mes'),
                              data.get('first_mes'))[:5000],
        'is_private': bool(ext.get('is_private', data.get('is_private', False))),
    }
    return fields


def _read_png_card(raw):
    """Достаёт JSON карточки из tEXt-чанка ``chara`` PNG-файла."""
    from PIL import Image

    try:
        img = Image.open(io.BytesIO(raw))
        img.load()
        text = getattr(img, 'text', None) or {}
    except Exception:
        raise CardError(t('error.card_unreadable'))
    payload = text.get('chara') or text.get('ccv3')
    if not payload:
        raise CardError(t('error.card_no_metadata'))
    try:
        decoded = base64.b64decode(payload)
        data = json.loads(decoded.decode('utf-8'))
    except (binascii.Error, UnicodeDecodeError, json.JSONDecodeError, ValueError, TypeError):
        raise CardError(t('error.card_bad_metadata'))
    # Некоторые генераторы пишут JSON строкой (двойная сериализация).
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except json.JSONDecodeError:
            raise CardError(t('error.card_bad_metadata'))
    if not isinstance(data, dict):
        raise CardError(t('error.card_bad_metadata'))
    return data


def parse_character_card(raw, filename=''):
    """Разбирает загруженный файл карточки (JSON или PNG с метаданными).

    Возвращает dict с полями name/behavior/appearance/first_message/
    is_private. Ошибки — CardError с локализованным текстом.
    """
    if not raw:
        raise CardError(t('error.no_file'))
    if len(raw) > MAX_IMPORT_BYTES:
        raise CardError(t('error.card_too_big'))

    is_png = raw[:8] == b'\x89PNG\r\n\x1a\n' or filename.lower().endswith('.png')
    if is_png:
        payload = _read_png_card(raw)
    else:
        try:
            payload = json.loads(raw.decode('utf-8-sig'))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise CardError(t('error.card_unreadable'))
    if not isinstance(payload, dict):
        raise CardError(t('error.card_unreadable'))
    return _from_dict(payload)

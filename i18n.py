"""Локализация интерфейса: русский и английский.

Язык определяется в таком порядке:
1. ``g.locale`` — принудительно заданный язык (фоновые задачи, тесты);
2. cookie ``lang`` — явный выбор пользователя (переключатель в настройках
   и на страницах входа);
3. ``user.language`` — сохранённая настройка аккаунта;
4. заголовок ``Accept-Language`` браузера — автоопределение при первом входе;
5. ``DEFAULT_LANGUAGE`` — русский.

Строки для JavaScript передаются клиенту словарём ``window.I18N`` целиком
(ключи плоские, ``{name}`` — плейсхолдеры); хелперы ``t``/``tn`` объявлены
в ``static/js/main.js``.
"""
from datetime import datetime

from flask import current_app, g, has_app_context, has_request_context, request
from markupsafe import escape

from translations.en import EN
from translations.ru import RU

DEFAULT_LANGUAGE = 'ru'
LANGUAGES = ('ru', 'en')
COOKIE_NAME = 'lang'
COOKIE_MAX_AGE = 365 * 24 * 60 * 60

# Варианты для переключателя в настройках и на страницах входа.
LANGUAGE_CHOICES = [
    {'code': 'ru', 'native': 'Русский', 'flag': '🇷🇺'},
    {'code': 'en', 'native': 'English', 'flag': '🇬🇧'},
]

_DATE_FORMATS = {
    'ru': {'date': '%d.%m.%Y', 'datetime': '%d.%m.%Y %H:%M', 'short': '%d.%m %H:%M:%S'},
    'en': {'date': '%m/%d/%Y', 'datetime': '%m/%d/%Y %H:%M', 'short': '%m/%d %H:%M:%S'},
}


TRANSLATIONS = {'ru': RU, 'en': EN}

class _Lazy:
    """Отложенная строка для WTForms: переводится в момент рендера.

    Позволяет объявлять подписи и сообщения валидаторов один раз, а
    показывать их на языке текущего запроса.
    """

    __slots__ = ('key', 'params')

    def __init__(self, key, **params):
        self.key = key
        self.params = params

    def __str__(self):
        return t(self.key, **self.params)

    def __repr__(self):
        return f'Lazy({self.key!r})'

    def __mod__(self, params):
        # WTForms форматирует сообщения валидаторов через ``message % dict(...)``
        # (Length, NumberRange); накапливаем параметры до момента перевода.
        merged = dict(self.params)
        if isinstance(params, dict):
            merged.update(params)
        return _Lazy(self.key, **merged)

    def __html__(self):
        return str(escape(str(self)))


def lazy(key, **params):
    """Публичный конструктор отложенной строки (аналог gettext_lazy)."""
    return _Lazy(key, **params)


def normalize_language(value):
    """Приводит код языка к поддерживаемому или возвращает None."""
    if not value:
        return None
    code = str(value).strip().lower().replace('_', '-')
    if code in LANGUAGES:
        return code
    base = code.split('-', 1)[0]
    return base if base in LANGUAGES else None


def set_locale_override(lang):
    """Принудительно задаёт язык в текущем контексте (фоновые задачи, тесты)."""
    if has_app_context():
        g.locale = normalize_language(lang)


def _from_header(header):
    """Автоопределение по Accept-Language браузера."""
    if not header:
        return None
    best = None
    best_q = -1.0
    for part in header.split(','):
        piece = part.strip().split(';')
        if not piece or not piece[0]:
            continue
        code = piece[0].strip().lower()
        quality = 1.0
        for param in piece[1:]:
            param = param.strip()
            if param.startswith('q='):
                try:
                    quality = float(param[2:])
                except ValueError:
                    quality = 0.0
        lang = normalize_language(code)
        if lang and quality > best_q:
            best, best_q = lang, quality
    return best


def get_locale():
    """Текущий язык интерфейса (см. порядок определения в шапке модуля)."""
    if not has_app_context():
        return DEFAULT_LANGUAGE

    forced = g.get('locale')
    if forced in LANGUAGES:
        return forced

    if not has_request_context():
        return _default_language()

    cookie_lang = normalize_language(request.cookies.get(COOKIE_NAME))
    if cookie_lang:
        return cookie_lang

    try:
        from flask_login import current_user
        if current_user.is_authenticated:
            user_lang = normalize_language(getattr(current_user, 'language', ''))
            if user_lang:
                return user_lang
    except Exception:
        pass

    header_lang = _from_header(request.headers.get('Accept-Language', ''))
    if header_lang:
        return header_lang

    return _default_language()


def _default_language():
    if has_app_context():
        code = normalize_language(current_app.config.get('DEFAULT_LANGUAGE'))
        if code:
            return code
    return DEFAULT_LANGUAGE


def translate(lang, key, **params):
    """Перевод на ЯВНО заданный язык, без обращения к текущему контексту.

    Нужен фоновым задачам и потокам (SSE-генерация, бэкапы), где нет
    запроса и нельзя положиться на cookie/Accept-Language.
    """
    lang = normalize_language(lang) or DEFAULT_LANGUAGE
    text = TRANSLATIONS.get(lang, {}).get(key)
    if text is None:
        text = RU.get(key)
    if text is None:
        return key
    if params:
        try:
            text = text.format(**params)
        except (KeyError, IndexError, ValueError):
            pass
    return text


def t(key, **params):
    """Перевод строки по ключу с подстановкой ``{name}``-плейсхолдеров."""
    return translate(get_locale(), key, **params)


def _plural_index(lang, n):
    n = abs(int(n))
    if lang == 'ru':
        if n % 10 == 1 and n % 100 != 11:
            return 0
        if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14):
            return 1
        return 2
    return 0 if n == 1 else 1


def tn(key, n):
    """Перевод с числом и правильной формой множественного числа.

    Строки с формами хранятся через ``|``: RU — 3 формы, EN — 2.
    """
    text = t(key)
    if '|' not in text:
        return t(key, n=n)
    forms = text.split('|')
    index = min(_plural_index(get_locale(), n), len(forms) - 1)
    try:
        return forms[index].format(n=n)
    except (KeyError, IndexError, ValueError):
        return forms[index]


def js_translations():
    """Словарь текущего языка для клиентского ``window.I18N``.

    Ключи ``prompt.*`` — серверные шаблоны системных промптов LLM:
    они не нужны в браузере и не передаются.
    """
    lang = get_locale()
    merged = dict(RU)
    merged.update(TRANSLATIONS.get(lang, {}))
    return {k: v for k, v in merged.items() if not k.startswith('prompt.')}


def set_language_cookie(response, lang):
    """Ставит cookie выбранного языка (год), не трогая остальные настройки."""
    code = normalize_language(lang)
    if not code:
        return response
    response.set_cookie(
        COOKIE_NAME, code,
        max_age=COOKIE_MAX_AGE,
        samesite='Lax',
        httponly=False,  # код языка не секрет; пусть видят и скрипты
        path='/',
    )
    return response


def _strftime(value, kind):
    if not value:
        return ''
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError:
            return value
    fmt = _DATE_FORMATS.get(get_locale(), _DATE_FORMATS[DEFAULT_LANGUAGE])[kind]
    return value.strftime(fmt)


def format_date(value):
    """Дата в формате текущего языка (01.02.2026 / 02/01/2026)."""
    return _strftime(value, 'date')


def format_datetime(value):
    """Дата и время в формате текущего языка."""
    return _strftime(value, 'datetime')


def format_short_datetime(value):
    """Короткие дата и время (для таблиц логов)."""
    return _strftime(value, 'short')


def init_app(app):
    """Регистрирует хелперы в Jinja и контекстный процессор языка."""
    app.jinja_env.globals.update(
        t=t,
        tn=tn,
        js_translations=js_translations,
        format_date=format_date,
        format_datetime=format_datetime,
        format_short_datetime=format_short_datetime,
    )

    @app.context_processor
    def inject_i18n():
        return {
            'locale': get_locale(),
            'language_choices': LANGUAGE_CHOICES,
            'available_languages': LANGUAGES,
        }

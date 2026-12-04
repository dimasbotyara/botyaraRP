import logging
import os
import secrets

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:  # python-dotenv необязателен
    pass

basedir = os.path.abspath(os.path.dirname(__file__))

logger = logging.getLogger(__name__)


def _secret_key():
    """Секрет сессий берётся только из окружения.

    Если SECRET_KEY не задан, генерируем случайный одноразовый ключ:
    приложение остаётся работоспособным для локальной разработки, но
    известного «запасного» секрета в коде больше нет. Сессии при таком
    запуске не переживают перезапуск — задайте SECRET_KEY в .env.
    """
    key = os.environ.get('SECRET_KEY')
    if key:
        return key
    logger.warning(
        'SECRET_KEY не задан: сгенерирован временный случайный ключ. '
        'Сессии сбросятся после перезапуска. Задайте SECRET_KEY в .env '
        '(см. .env.example).'
    )
    return secrets.token_hex(32)


def _env_int(name, default):
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        logger.warning('Некорректное значение %s, используется %s', name, default)
        return default


class Config:
    SECRET_KEY = _secret_key()
    SQLALCHEMY_DATABASE_URI = os.environ.get('DATABASE_URL') or (
        'sqlite:///' + os.path.join(basedir, 'instance', 'app.db'))
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    UPLOAD_FOLDER = os.path.join(basedir, 'static', 'uploads')
    # Общий лимит тела запроса. Восстановление больших бэкапов тоже
    # ограничено этим значением — увеличьте MAX_CONTENT_LENGTH_MB при
    # необходимости (аватарки отдельно ограничены 10 МБ в коде).
    MAX_CONTENT_LENGTH = _env_int('MAX_CONTENT_LENGTH_MB', 10) * 1024 * 1024
    MAX_AVATAR_SIZE = 10 * 1024 * 1024

    # Запуск: по умолчанию только локальный интерфейс и без debug.
    HOST = os.environ.get('HOST', '127.0.0.1')
    PORT = _env_int('PORT', 5100)
    DEBUG = os.environ.get('FLASK_DEBUG', '0') == '1'

    # Сессии
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = 'Lax'

    DEFAULT_SITE_NAME = 'AI Roleplay'
    # Язык по умолчанию, если ни cookie, ни настройка аккаунта, ни
    # Accept-Language браузера не дали поддерживаемый язык.
    DEFAULT_LANGUAGE = os.environ.get('DEFAULT_LANGUAGE', 'ru')
    DEFAULT_LM_STUDIO_HOST = '127.0.0.1'
    DEFAULT_LM_STUDIO_PORT = 1234
    DEFAULT_GLOBAL_SYSTEM_PROMPT = 'Ты — ролплей-персонаж. Отвечай в стиле своего персонажа, будь креативным и интересным.'
    DEFAULT_TOKEN_LIMIT_PER_HOUR = 32000
    DEFAULT_CONTEXT_SIZE = _env_int('LM_CONTEXT_SIZE', 8000)  # токенов, переопределяется в админке
    DEFAULT_MAX_RESPONSE_TOKENS = _env_int('LM_MAX_RESPONSE_TOKENS', 2048)

    # Таймауты обращения к LM Studio (секунды): отдельно на соединение
    # и на чтение очередного куска потока.
    LM_STUDIO_CONNECT_TIMEOUT = _env_int('LM_STUDIO_CONNECT_TIMEOUT', 5)
    LM_STUDIO_READ_TIMEOUT = _env_int('LM_STUDIO_READ_TIMEOUT', 120)
    VISION_TIMEOUT = _env_int('VISION_TIMEOUT', 120)

    # Ограничение попыток входа (на один IP+логин)
    LOGIN_ATTEMPT_LIMIT = _env_int('LOGIN_ATTEMPT_LIMIT', 10)
    LOGIN_ATTEMPT_WINDOW = _env_int('LOGIN_ATTEMPT_WINDOW', 15 * 60)

import logging
import os
import re
import secrets

basedir = os.path.abspath(os.path.dirname(__file__))

logger = logging.getLogger(__name__)


def _atomic_write(path, content):
    tmp_path = path + '.tmp'
    with open(tmp_path, 'w', encoding='utf-8') as f:
        f.write(content)
    os.replace(tmp_path, path)


def ensure_env_file(env_path=None, example_path=None):
    """Автогенерация .env с секретным ключом при первом запуске.

    - .env нет: создаём из .env.example (или с нуля) и вписываем
      случайный SECRET_KEY — сессии переживают перезапуск сразу;
    - .env есть, но SECRET_KEY пуст/отсутствует: дописываем ключ,
      остальные значения не трогаем.

    Файл получает права 0600 (секрет доступен только владельцу).
    """
    env_path = env_path or os.path.join(basedir, '.env')
    example_path = example_path or os.path.join(basedir, '.env.example')
    try:
        if not os.path.exists(env_path):
            template = ''
            if os.path.exists(example_path):
                with open(example_path, encoding='utf-8') as f:
                    template = f.read()
            key = secrets.token_hex(32)
            if re.search(r'^SECRET_KEY=.*$', template, flags=re.M):
                content = re.sub(r'^SECRET_KEY=.*$', f'SECRET_KEY={key}', template, count=1, flags=re.M)
            else:
                content = f'SECRET_KEY={key}\n' + template
            _atomic_write(env_path, content)
            logger.info('.env создан автоматически, SECRET_KEY сгенерирован: %s', env_path)
        else:
            with open(env_path, encoding='utf-8') as f:
                content = f.read()
            match = re.search(r'^SECRET_KEY=(.*)$', content, flags=re.M)
            value = match.group(1).strip().strip('\'"') if match else ''
            if not value:
                key = secrets.token_hex(32)
                if match:
                    content = re.sub(r'^SECRET_KEY=.*$', f'SECRET_KEY={key}', content, count=1, flags=re.M)
                else:
                    content = content.rstrip('\n') + f'\n\n# Сгенерировано автоматически при запуске.\nSECRET_KEY={key}\n'
                _atomic_write(env_path, content)
                logger.info('SECRET_KEY был пуст: ключ сгенерирован и записан в %s', env_path)
            else:
                return  # ключ уже задан — ничего не меняем
        try:
            os.chmod(env_path, 0o600)
        except OSError:
            pass  # например, ФС без POSIX-прав — не критично
    except OSError:
        logger.warning('Не удалось создать/обновить .env (%s): проверьте права на папку', env_path, exc_info=True)


# SECRET_KEY из окружения важнее файла (так задают ключ в CI/e2e).
# Иначе при первом запуске .env генерируется сам, до load_dotenv().
if not os.environ.get('SECRET_KEY'):
    ensure_env_file()

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:  # python-dotenv необязателен
    pass


def _secret_key():
    """Секрет сессий: окружение или .env (генерируется автоматически).

    Если .env записать не удалось (например, read-only ФС), остаётся
    запасной вариант — случайный одноразовый ключ: приложение работает,
    но сессии сбросятся после перезапуска.
    """
    key = os.environ.get('SECRET_KEY')
    if key:
        return key
    logger.warning(
        'SECRET_KEY не задан и .env недоступен для записи: сгенерирован '
        'временный случайный ключ. Сессии сбросятся после перезапуска.'
    )
    return secrets.token_hex(32)


def _env_int(name, default):
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        logger.warning('Некорректное значение %s, используется %s', name, default)
        return default


def _env_float(name, default):
    try:
        return float(os.environ.get(name, default))
    except (TypeError, ValueError):
        logger.warning('Некорректное значение %s, используется %s', name, default)
        return default


def _env_bool(name, default=False):
    val = os.environ.get(name)
    if val is None:
        return default
    return str(val).strip().lower() in ('1', 'true', 'yes', 'on')


class Config:
    SECRET_KEY = _secret_key()
    SQLALCHEMY_DATABASE_URI = os.environ.get('DATABASE_URL') or (
        'sqlite:///' + os.path.join(basedir, 'instance', 'app.db'))
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    # Пользовательские изображения хранятся вне Flask static root:
    # доступ к аватарам проходит через проверяющий права маршрут.
    UPLOAD_FOLDER = os.path.join(basedir, 'instance', 'uploads')
    # Однократный перенос файлов из прежней публичной папки при обновлении.
    LEGACY_UPLOAD_FOLDER = os.path.join(basedir, 'static', 'uploads')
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

    DEFAULT_SITE_NAME = 'botyaraRP'
    # Язык по умолчанию, если ни cookie, ни настройка аккаунта, ни
    # Accept-Language браузера не дали поддерживаемый язык.
    DEFAULT_LANGUAGE = os.environ.get('DEFAULT_LANGUAGE', 'ru')
    DEFAULT_LM_STUDIO_HOST = '127.0.0.1'
    DEFAULT_LM_STUDIO_PORT = 1234
    DEFAULT_GLOBAL_SYSTEM_PROMPT = 'Ты — ролплей-персонаж. Отвечай в стиле своего персонажа, будь креативным и интересным.'
    # Лимит токенов в час опционален и выключен по умолчанию.
    TOKEN_LIMIT_ENABLED = _env_bool('TOKEN_LIMIT_ENABLED', False)
    DEFAULT_TOKEN_LIMIT_PER_HOUR = 32000
    DEFAULT_CONTEXT_SIZE = _env_int('LM_CONTEXT_SIZE', 8000)  # токенов, переопределяется в админке
    DEFAULT_MAX_RESPONSE_TOKENS = _env_int('LM_MAX_RESPONSE_TOKENS', 2048)

    # Таймауты обращения к LM Studio (секунды): отдельно на соединение
    # и на чтение очередного куска потока.
    LM_STUDIO_CONNECT_TIMEOUT = _env_int('LM_STUDIO_CONNECT_TIMEOUT', 5)
    LM_STUDIO_READ_TIMEOUT = _env_int('LM_STUDIO_READ_TIMEOUT', 120)
    # Необязательная проверка модели в /readyz. По умолчанию readiness
    # зависит только от обязательных локальных компонентов приложения.
    READINESS_CHECK_LM_STUDIO = _env_bool('READINESS_CHECK_LM_STUDIO', False)
    READINESS_LM_TIMEOUT = _env_float('READINESS_LM_TIMEOUT', 1.0)
    VISION_TIMEOUT = _env_int('VISION_TIMEOUT', 120)

    # Ограничение попыток входа (на один IP+логин)
    LOGIN_ATTEMPT_LIMIT = _env_int('LOGIN_ATTEMPT_LIMIT', 10)
    LOGIN_ATTEMPT_WINDOW = _env_int('LOGIN_ATTEMPT_WINDOW', 15 * 60)

    # Файл администраторов: ники через пробел/запятую/с новой строки.
    # Читается на лету (фоновый поток + проверка на каждом запросе),
    # выдача прав через админку тоже обновляет файл.
    ADMINS_FILE = os.environ.get('ADMINS_FILE') or os.path.join(basedir, 'admins.txt')
    ADMINS_FILE_WATCH = True
    ADMINS_WATCH_INTERVAL = _env_float('ADMINS_WATCH_INTERVAL', 1.0)

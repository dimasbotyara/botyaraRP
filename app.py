import copy
import hashlib
import logging
import os

import click
import requests as http_requests
import sqlalchemy as sa
from flask import Flask, g, jsonify, request, url_for
from flask_login import LoginManager
from flask_migrate import Migrate, stamp, upgrade
from flask_wtf import CSRFProtect
from sqlalchemy import event, inspect, text
from werkzeug.routing import IntegerConverter, ValidationError

from config import Config
from models import SiteSettings, User, db
from services.request_params import SQLITE_INT_MAX
from services.sqlite_diagnostics import lock_kind


class _BoundedIntConverter(IntegerConverter):
    """int-конвертер URL, не пропускающий значения вне диапазона SQLite.

    SQLite INTEGER — знаковое 64-битное число. Маршруты вида
    ``/chat/context/<int:chat_id>`` принимали любое целое из URL, и запрос
    в БД падал с ``OverflowError`` (HTTP 500). Теперь такой путь не
    матчится и отдаётся обычный 404.
    """

    def to_python(self, value):
        parsed = super().to_python(value)
        if abs(parsed) > SQLITE_INT_MAX:
            raise ValidationError()
        return parsed


login_manager = LoginManager()
login_manager.login_view = 'auth.login'
login_manager.login_message_category = 'info'

csrf = CSRFProtect()
migrate = Migrate()

# Настройки каждого нового SQLite-соединения основной базы:
# - WAL: читатели не блокируют писателя (waitress обслуживает запросы
#   параллельно, SQLite-файл у нас один);
# - busy_timeout: вместо мгновенного «database is locked» соединение
#   ждёт освобождения блокировки до 15 секунд;
# - synchronous=NORMAL: при WAL это безопасный и быстрый компромисс
#   (транзакции не теряются при падении процесса, только при отказе ОС);
# - foreign_keys=ON: SQLite по умолчанию не проверяет внешние ключи.
_SQLITE_PRAGMAS = (
    'PRAGMA journal_mode=WAL',
    'PRAGMA synchronous=NORMAL',
    'PRAGMA busy_timeout=15000',
    'PRAGMA foreign_keys=ON',
)

def _column_ddl(column, dialect):
    """DDL для ``ALTER TABLE ... ADD COLUMN`` по описанию колонки модели.

    Берём тип из модели и скалярный default (``default=False`` → 0 и т. п.).
    SQLite не умеет добавлять NOT NULL-колонку без значения, поэтому для
    NOT NULL без default подставляем пустое значение по типу.
    """
    ddl = column.type.compile(dialect=dialect)
    default_sql = None
    default = column.default
    if default is not None and default.is_scalar:
        value = default.arg
        if isinstance(value, bool):
            default_sql = '1' if value else '0'
        elif isinstance(value, (int, float)):
            default_sql = repr(value)
        elif isinstance(value, str):
            default_sql = "'" + value.replace("'", "''") + "'"
    if not column.nullable and default_sql is None:
        if isinstance(column.type, (sa.String, sa.Text)):
            default_sql = "''"
        elif isinstance(column.type, (sa.Integer, sa.Float, sa.Numeric, sa.Boolean)):
            default_sql = '0'
    if default_sql is not None:
        ddl += f' DEFAULT {default_sql}'
    if not column.nullable and default_sql is not None:
        ddl += ' NOT NULL'
    return ddl


def ensure_schema():
    """Дополняет старую SQLite-базу (до миграций) колонками и индексами.

    Раньше здесь был жёсткий список колонок, и любая колонка, добавленная
    позже миграцией, оставалась отсутствующей: база без ``alembic_version``
    получала stamp head, а первый же запрос к модели падал с
    ``no such column`` (например, ``site_settings.temperature``). Теперь
    недостающие колонки и индексы выводятся из моделей, поэтому старая база
    приводится к актуальной схеме автоматически.
    """
    logger = logging.getLogger(__name__)
    inspector = inspect(db.engine)
    tables = set(inspector.get_table_names())
    dialect = db.engine.dialect
    conn = db.session.connection()
    for table in db.metadata.sorted_tables:
        if table.name not in tables:
            continue
        existing = {c['name'] for c in inspector.get_columns(table.name)}
        for column in table.columns:
            if column.name in existing:
                continue
            ddl = _column_ddl(column, dialect)
            conn.execute(text(f'ALTER TABLE {table.name} ADD COLUMN {column.name} {ddl}'))
            logger.info('Схема: добавлена колонка %s.%s', table.name, column.name)
    # Индексы создаются после колонок (индекс может ссылаться на новую).
    for table in db.metadata.sorted_tables:
        if table.name not in tables:
            continue
        for index in sorted(table.indexes, key=lambda i: i.name or ''):
            index.create(bind=conn, checkfirst=True)
    db.session.commit()


def init_schema(app):
    """Схема БД через миграции Alembic (аудит п. 47).

    - свежая база: применяем все миграции (upgrade);
    - старая база без alembic_version (создана create_all до миграций):
      дополняем известные колонки и помечаем текущей ревизией (stamp);
    - база под управлением миграций: применяем новые миграции.

    Выполняется автоматически при старте, вручную — `flask db upgrade`.
    """
    with app.app_context():
        tables = set(inspect(db.engine).get_table_names())
        if tables and 'alembic_version' not in tables:
            ensure_schema()
            stamp(revision='head')
            logging.getLogger(__name__).info('Схема: существующая база взята под управление миграций (stamp head)')
        else:
            upgrade()


def make_static_url(app):
    """Хелпер ссылок на static с версией файла (cache-busting).

    URL получает ``?v=<hash>`` из содержимого файла, поэтому после
    обновления CSS/JS браузеры сразу берут свежую версию без Ctrl+F5.
    mtime-кеш в памяти процесса позволяет не читать файлы на каждый
    запрос: хеш пересчитывается только при изменении файла.
    """
    root = app.static_folder
    cache = {}

    def static_url(filename):
        filename = str(filename).lstrip('/')
        url = url_for('static', filename=filename)
        path = os.path.join(root, filename)
        try:
            mtime = os.stat(path).st_mtime_ns
        except OSError:
            return url  # нет файла — отдаём как есть (404 покажет Flask)

        cached = cache.get(filename)
        if cached and cached[0] == mtime:
            return f'{url}?v={cached[1]}'

        try:
            with open(path, 'rb') as f:
                digest = hashlib.md5(f.read()).hexdigest()[:8]  # noqa: S324 — не для безопасности
        except OSError:
            return url
        cache[filename] = (mtime, digest)
        return f'{url}?v={digest}'

    return static_url


def _localized_login_message():
    """Flash-сообщение «войдите в аккаунт» на языке текущего запроса."""
    from i18n import t
    return t('flash.login_required')


def _configure_sqlite(engine):
    """Вешает PRAGMA-хук на SQLite-движок (см. _SQLITE_PRAGMAS).

    Событие connect срабатывает на КАЖДОЕ новое соединение пула, поэтому
    настройки не теряются после реконнекта. Хук идемпотентен: повторная
    настройка того же движка ничего не ломает.
    """
    if engine.dialect.name != 'sqlite':
        return

    @event.listens_for(engine, 'handle_error')
    def _report_sqlite_lock(context):
        # Не записываем SQL, параметры или текст исключения.
        kind = lock_kind(context.original_exception)
        if kind:
            logging.getLogger('sqlite_diagnostics').warning(
                'sqlite_lock_failure database=main kind=%s', kind)

    @event.listens_for(engine, 'connect')
    def _set_sqlite_pragmas(dbapi_conn, connection_record):
        cursor = dbapi_conn.cursor()
        try:
            for pragma in _SQLITE_PRAGMAS:
                cursor.execute(pragma)
        finally:
            cursor.close()


class _ColorConsoleFormatter(logging.Formatter):
    """Compact console logs with optional ANSI colors, respecting NO_COLOR."""

    COLORS = {
        logging.DEBUG: '\033[90m',
        logging.INFO: '\033[36m',
        logging.WARNING: '\033[33m',
        logging.ERROR: '\033[31m',
        logging.CRITICAL: '\033[1;31m',
    }
    RESET = '\033[0m'

    def __init__(self, *, use_color):
        super().__init__(
            fmt='%(asctime)s %(levelname)s %(name)s: %(message)s',
            datefmt='%H:%M:%S',
        )
        self.use_color = use_color

    def format(self, record):
        formatted_record = copy.copy(record)
        if self.use_color:
            color = self.COLORS.get(formatted_record.levelno)
            if color:
                formatted_record.levelname = (
                    f'{color}{formatted_record.levelname}{self.RESET}'
                )
        return super().format(formatted_record)


def create_app():
    console_handler = logging.StreamHandler()
    console_handler.setFormatter(_ColorConsoleFormatter(
        use_color=console_handler.stream.isatty() and not os.environ.get('NO_COLOR')
    ))
    logging.basicConfig(level=logging.INFO, handlers=[console_handler])

    app = Flask(__name__)
    app.config.from_object(Config)

    # Ограниченный int-конвертер URL: SQLite не биндит целые больше
    # 64 бит, и /chat/context/99999999999999999999999 падал с
    # OverflowError (HTTP 500). Теперь такой путь просто не матчится (404).
    app.url_map.converters['int'] = _BoundedIntConverter

    # Оверлей настроек: прямой переход на /settings/ открывает панель
    # поверх экрана; шаблон определяет это по флагу settings_open.
    # Ссылки на статику с версией файла: static_url('css/base.css').
    # Пользовательские изображения идут через character.avatar, а не
    # через public static, чтобы проверять доступ к приватным персонажам.
    app.jinja_env.globals['static_url'] = make_static_url(app)

    @app.context_processor
    def inject_settings_open():
        from flask import request
        from flask_login import current_user

        from routes.settings import ACCENT_COLORS, THEME_BY_ID, THEMES, resolve_accent, resolve_theme

        user_authenticated = bool(getattr(current_user, 'is_authenticated', False))
        active_theme = resolve_theme(current_user.theme if user_authenticated else None)
        active_accent = resolve_accent(current_user.accent_color if user_authenticated else None)
        return {
            'settings_open': request.args.get('panel') == 'settings',
            'themes': THEMES,
            'accent_colors': ACCENT_COLORS,
            'active_theme': active_theme,
            'active_accent': active_accent,
            'active_theme_mantle': THEME_BY_ID[active_theme]['mantle'],
        }

    # Загруженные аватары должны храниться вне public static. При обновлении
    # старые static/uploads автоматически переезжают в закрытую папку; если
    # убрать старую публичную папку не удалось, приложение не стартует.
    from services.avatar_storage import prepare_avatar_storage
    prepare_avatar_storage(
        app.config['UPLOAD_FOLDER'],
        app.config.get('LEGACY_UPLOAD_FOLDER'),
        app.static_folder,
    )
    instance_path = os.path.join(os.path.abspath(os.path.dirname(__file__)), 'instance')
    os.makedirs(instance_path, exist_ok=True)

    db.init_app(app)

    # Flask-SQLAlchemy 3.x создаёт движки в init_app, поэтому хук вешается
    # сразу на основной движок. Аудит п. 3: раньше WAL был только у
    # queue.db, а app.db под потоками waitress ловила «database is locked».
    with app.app_context():
        _configure_sqlite(db.engine)

    login_manager.init_app(app)
    # render_as_batch: SQLite не умеет многие ALTER — Alembic будет
    # пересоздавать таблицы через batch-операции.
    migrate.init_app(app, db, render_as_batch=True)
    # Общая CSRF-защита для всех изменяющих запросов, включая JSON/fetch
    # (аудит п. 6). Токен доступен шаблонам через csrf_token() и уходит
    # в fetch заголовком X-CSRFToken (см. static/js/main.js).
    csrf.init_app(app)

    # Локализация интерфейса (русский/английский): t/tn/format_date в Jinja,
    # автоопределение языка по cookie -> аккаунту -> Accept-Language.
    import i18n
    i18n.init_app(app)

    @login_manager.user_loader
    def load_user(user_id):
        return db.session.get(User, int(user_id))

    # Регистрируем blueprints
    from routes.account import account_bp
    from routes.admin import admin_bp
    from routes.auth import auth_bp
    from routes.character import character_bp
    from routes.chat import chat_bp
    from routes.leaderboard import leaderboard_bp
    from routes.main import main_bp
    from routes.profile import profile_bp
    from routes.settings import settings_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(main_bp)
    app.register_blueprint(chat_bp)
    app.register_blueprint(character_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(settings_bp)
    app.register_blueprint(leaderboard_bp)
    app.register_blueprint(profile_bp)
    app.register_blueprint(account_bp)

    # Health-check для развёртывания (аудит п. 53)
    @app.route('/healthz')
    def healthz():
        # Liveness: процесс Flask отвечает. Проверка зависимостей вынесена
        # в /readyz, чтобы рестарт-менеджер не перезапускал живой сервис
        # из-за временной недоступности БД или LM Studio.
        return jsonify({'status': 'ok'})

    @app.route('/readyz')
    def readyz():
        """Проверка готовности обязательных зависимостей.

        LM Studio проверяется только при явной настройке: модель может быть
        намеренно выключена, а запрос к ней не должен замедлять liveness.
        """
        checks = {'database': 'ok', 'queue': 'ok', 'lm_studio': 'skipped'}
        failures = []

        try:
            db.session.execute(text('SELECT 1'))
        except Exception as e:
            checks['database'] = 'error'
            failures.append('database')
            logging.getLogger(__name__).error(
                'Readiness check failed component=database error_type=%s', type(e).__name__
            )

        try:
            from services.queue_service import generation_queue
            generation_queue.queue_size()
        except Exception as e:
            checks['queue'] = 'error'
            failures.append('queue')
            logging.getLogger(__name__).error(
                'Readiness check failed component=queue error_type=%s', type(e).__name__
            )

        if app.config.get('READINESS_CHECK_LM_STUDIO', False):
            try:
                settings = SiteSettings.get_settings()
                timeout = max(0.1, float(app.config.get('READINESS_LM_TIMEOUT', 1.0)))
                response = http_requests.get(
                    f'http://{settings.lm_studio_host}:{settings.lm_studio_port}/v1/models',
                    timeout=(timeout, timeout),
                )
                if response.status_code == 200:
                    checks['lm_studio'] = 'ok'
                else:
                    checks['lm_studio'] = 'error'
                    failures.append('lm_studio')
            except Exception as e:
                checks['lm_studio'] = 'error'
                failures.append('lm_studio')
                logging.getLogger(__name__).warning(
                    'Readiness check failed component=lm_studio error_type=%s', type(e).__name__
                )

        return jsonify({
            'status': 'error' if failures else 'ok',
            'checks': checks,
        }), (503 if failures else 200)

    # Контекстный процессор: имя сайта берётся из кеша настроек,
    # чтобы не ходить в БД на каждом запросе (аудит п. 46).
    @app.context_processor
    def inject_site_settings():
        token_limit_enabled = bool(app.config.get('TOKEN_LIMIT_ENABLED', False))
        try:
            values = SiteSettings.get_cached_values()
            site_name = values.get('site_name') or 'botyaraRP'
            if site_name.strip().lower() == 'ai roleplay':
                site_name = 'botyaraRP'
            return {
                'site_name': site_name,
                'site_settings': None,
                'token_limit_enabled': token_limit_enabled,
            }
        except Exception:
            return {
                'site_name': 'botyaraRP',
                'site_settings': None,
                'token_limit_enabled': token_limit_enabled,
            }

    # Cookie языка — носитель ТОЛЬКО явного выбора. Автоопределение по
    # Accept-Language не фиксируется, иначе сайт «прилипал» бы к локали
    # первого визита и переставал слушать браузер.
    #
    # Важно: сессии Flask ставят Set-Cookie с no-store и затирают прежний
    # заголовок, поэтому cookie выставляется здесь, последним after_request,
    # — а не при рендере страниц.
    #
    # 1) ?lang=... на страницах входа и в любых ссылках — явный выбор;
    # 2) выбор в оверлее настроек (g.language_selected из /settings/update).
    @app.after_request
    def persist_language_cookie(response):
        try:
            from i18n import normalize_language, set_language_cookie
            lang = normalize_language(request.args.get('lang'))
            if not lang:
                lang = getattr(g, 'language_selected', None)
            if lang:
                set_language_cookie(response, lang)
        except Exception:
            logging.getLogger(__name__).debug('Не удалось сохранить язык в cookie')
        return response

    init_schema(app)
    with app.app_context():
        # Инициализируем настройки сайта если их нет
        SiteSettings.get_settings()

    # Администраторы из admins.txt: файл создаётся при первом запуске,
    # изменения подхватываются на лету (поток + проверка на запросах).
    from services.admin_service import init_admins
    init_admins(app)

    # Очередь генерации, общая для нескольких процессов (аудит п. 21):
    # отдельный SQLite-файл рядом с основной базой (в бэкапы не попадает).
    uri = app.config['SQLALCHEMY_DATABASE_URI']
    if uri.startswith('sqlite:///'):
        from services.queue_service import SqliteGenerationQueue, generation_queue
        db_path = uri.replace('sqlite:///', '', 1)
        queue_path = os.path.join(os.path.dirname(db_path) or '.', 'queue.db')
        generation_queue.configure(SqliteGenerationQueue(queue_path))
    else:
        logging.getLogger(__name__).warning(
            'База не SQLite: очередь генерации работает в памяти одного процесса')

    # Сообщение «требуется вход» берётся из словаря в момент запроса.
    @login_manager.unauthorized_handler
    def unauthorized():
        from flask import flash, redirect, url_for
        flash(_localized_login_message(), 'info')
        return redirect(url_for('auth.login', next=request.full_path.rstrip('?')))

    register_cli(app)
    return app


def register_cli(app):
    from services.admin_service import set_admin

    @app.cli.command('make-admin')
    @click.argument('username')
    def make_admin(username):
        """Выдать права администратора существующему пользователю.

        Обновляет и БД, и admins.txt. То же самое можно сделать, вписав
        ник в admins.txt (применится на лету) или через админку сайта.
        """
        user = User.query.filter_by(username=username.strip().lower()).first()
        if not user:
            raise click.ClickException(
                f'Пользователь {username!r} не найден. Сначала зарегистрируйте его '
                f'или впишите ник в admins.txt — права выдадутся при регистрации.')
        set_admin(user, True)
        click.echo(f'Пользователь {user.username} теперь администратор (admins.txt обновлён).')

    @app.cli.command('revoke-admin')
    @click.argument('username')
    def revoke_admin(username):
        """Снять права администратора (БД + admins.txt)."""
        user = User.query.filter_by(username=username.strip().lower()).first()
        if not user:
            raise click.ClickException(f'Пользователь {username!r} не найден.')
        set_admin(user, False)
        click.echo(f'Права администратора сняты с {user.username} (admins.txt обновлён).')


if __name__ == '__main__':
    app = create_app()
    # Небезопасный dev-запуск — только при явном FLASK_DEBUG=1 (аудит п. 7).
    # Для production используйте serve.py (waitress, один процесс).
    app.run(host=app.config['HOST'], port=app.config['PORT'], debug=app.config['DEBUG'])

import logging
import os

import click
from flask import Flask, g, jsonify, request
from flask_login import LoginManager
from flask_migrate import Migrate, stamp, upgrade
from flask_wtf import CSRFProtect
from sqlalchemy import inspect, text

from config import Config
from models import SiteSettings, User, db

login_manager = LoginManager()
login_manager.login_view = 'auth.login'
login_manager.login_message_category = 'info'

csrf = CSRFProtect()
migrate = Migrate()

# Колонки, добавленные до появления миграций Alembic. Нужны только для
# перевода старых баз (созданных через create_all) под управление
# миграциями: недостающие колонки дополняются, затем база помечается
# текущей ревизией (stamp). Дальнейшие изменения схемы — через миграции.
_SCHEMA_ADDITIONS = {
    'site_settings': {
        'context_size': 'INTEGER DEFAULT 8000',
        'max_response_tokens': 'INTEGER DEFAULT 2048',
    },
    'messages': {
        'is_greeting': 'BOOLEAN DEFAULT 0',
    },
    'users': {
        'language': 'VARCHAR(5)',
    },
}


def ensure_schema():
    """Добавляет недостающие колонки в старую SQLite-базу (до миграций)."""
    inspector = inspect(db.engine)
    tables = set(inspector.get_table_names())
    for table, columns in _SCHEMA_ADDITIONS.items():
        if table not in tables:
            continue
        existing = {c['name'] for c in inspector.get_columns(table)}
        for name, ddl in columns.items():
            if name not in existing:
                db.session.execute(text(f'ALTER TABLE {table} ADD COLUMN {name} {ddl}'))
                logging.getLogger(__name__).info('Схема: добавлена колонка %s.%s', table, name)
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


def _localized_login_message():
    """Flash-сообщение «войдите в аккаунт» на языке текущего запроса."""
    from i18n import t
    return t('flash.login_required')


def create_app():
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s %(levelname)s %(name)s: %(message)s',
    )

    app = Flask(__name__)
    app.config.from_object(Config)

    # Оверлей настроек: прямой переход на /settings/ открывает панель
    # поверх экрана; шаблон определяет это по флагу settings_open.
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

    # Создаём папки если не существуют
    os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)
    instance_path = os.path.join(os.path.abspath(os.path.dirname(__file__)), 'instance')
    os.makedirs(instance_path, exist_ok=True)

    db.init_app(app)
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

    # Health-check для развёртывания (аудит п. 53)
    @app.route('/healthz')
    def healthz():
        try:
            db.session.execute(text('SELECT 1'))
            return jsonify({'status': 'ok'})
        except Exception:
            logging.getLogger(__name__).exception('Health-check: база недоступна')
            return jsonify({'status': 'error'}), 503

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

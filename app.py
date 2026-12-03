import logging
import os

import click
from flask import Flask, jsonify
from flask_login import LoginManager
from flask_wtf import CSRFProtect
from sqlalchemy import inspect, text

from config import Config
from models import SiteSettings, User, db

login_manager = LoginManager()
login_manager.login_view = 'auth.login'
login_manager.login_message = 'Пожалуйста, войдите в аккаунт'
login_manager.login_message_category = 'info'

csrf = CSRFProtect()

# Колонки, добавленные после первого релиза: create_all() не меняет
# существующие таблицы, поэтому недостающие колонки добавляем сами.
# Полноценные миграции (Alembic) — отдельная задача аудита (п. 47).
_SCHEMA_ADDITIONS = {
    'site_settings': {
        'context_size': 'INTEGER DEFAULT 8000',
        'max_response_tokens': 'INTEGER DEFAULT 2048',
    },
    'messages': {
        'is_greeting': 'BOOLEAN DEFAULT 0',
    },
}


def ensure_schema():
    """Добавляет недостающие колонки в существующую SQLite-базу."""
    inspector = inspect(db.engine)
    tables = set(inspector.get_table_names())
    for table, columns in _SCHEMA_ADDITIONS.items():
        if table not in tables:
            continue  # create_all уже создал таблицу со всеми колонками
        existing = {c['name'] for c in inspector.get_columns(table)}
        for name, ddl in columns.items():
            if name not in existing:
                db.session.execute(text(f'ALTER TABLE {table} ADD COLUMN {name} {ddl}'))
                logging.getLogger(__name__).info('Схема: добавлена колонка %s.%s', table, name)
    db.session.commit()


def create_app():
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s %(levelname)s %(name)s: %(message)s',
    )

    app = Flask(__name__)
    app.config.from_object(Config)

    # Создаём папки если не существуют
    os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)
    instance_path = os.path.join(os.path.abspath(os.path.dirname(__file__)), 'instance')
    os.makedirs(instance_path, exist_ok=True)

    db.init_app(app)
    login_manager.init_app(app)
    # Общая CSRF-защита для всех изменяющих запросов, включая JSON/fetch
    # (аудит п. 6). Токен доступен шаблонам через csrf_token() и уходит
    # в fetch заголовком X-CSRFToken (см. static/js/main.js).
    csrf.init_app(app)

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
        try:
            values = SiteSettings.get_cached_values()
            return {
                'site_name': values.get('site_name') or 'AI Roleplay',
                'site_settings': None,
            }
        except Exception:
            return {
                'site_name': 'AI Roleplay',
                'site_settings': None,
            }

    with app.app_context():
        db.create_all()
        ensure_schema()
        # Инициализируем настройки сайта если их нет
        SiteSettings.get_settings()

    register_cli(app)
    return app


def register_cli(app):
    @app.cli.command('make-admin')
    @click.argument('username')
    def make_admin(username):
        """Выдать права администратора существующему пользователю.

        Защищённая процедура вместо публичной регистрации (аудит п. 4):
        выполняется только с доступом к серверу/консоли.
        """
        user = User.query.filter_by(username=username.strip().lower()).first()
        if not user:
            raise click.ClickException(f'Пользователь {username!r} не найден. Сначала зарегистрируйте его.')
        user.is_admin = True
        db.session.commit()
        click.echo(f'Пользователь {user.username} теперь администратор.')

    @app.cli.command('revoke-admin')
    @click.argument('username')
    def revoke_admin(username):
        """Снять права администратора."""
        user = User.query.filter_by(username=username.strip().lower()).first()
        if not user:
            raise click.ClickException(f'Пользователь {username!r} не найден.')
        user.is_admin = False
        db.session.commit()
        click.echo(f'Права администратора сняты с {user.username}.')


if __name__ == '__main__':
    app = create_app()
    # Небезопасный dev-запуск — только при явном FLASK_DEBUG=1 (аудит п. 7).
    # Для production используйте serve.py (waitress, один процесс).
    app.run(host=app.config['HOST'], port=app.config['PORT'], debug=app.config['DEBUG'])

import os
from flask import Flask
from flask_login import LoginManager
from config import Config
from models import db, User, SiteSettings

login_manager = LoginManager()
login_manager.login_view = 'auth.login'
login_manager.login_message = 'Пожалуйста, войдите в аккаунт'
login_manager.login_message_category = 'info'

def create_app():
    app = Flask(__name__)
    app.config.from_object(Config)

    # Создаём папки если не существуют
    os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)
    os.makedirs(os.path.join(os.path.dirname(app.config['SQLALCHEMY_DATABASE_URI'].replace('sqlite:///', '')), ''), exist_ok=True)
    instance_path = os.path.join(os.path.abspath(os.path.dirname(__file__)), 'instance')
    os.makedirs(instance_path, exist_ok=True)

    db.init_app(app)
    login_manager.init_app(app)

    @login_manager.user_loader
    def load_user(user_id):
        return User.query.get(int(user_id))

    # Регистрируем blueprints
    from routes.auth import auth_bp
    from routes.main import main_bp
    from routes.chat import chat_bp
    from routes.character import character_bp
    from routes.admin import admin_bp
    from routes.settings import settings_bp
    from routes.leaderboard import leaderboard_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(main_bp)
    app.register_blueprint(chat_bp)
    app.register_blueprint(character_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(settings_bp)
    app.register_blueprint(leaderboard_bp)
	
    from routes.profile import profile_bp
    app.register_blueprint(profile_bp)
	
    # Контекстный процессор для доступа к настройкам сайта во всех шаблонах
    @app.context_processor
    def inject_site_settings():
        try:
            settings = SiteSettings.get_settings()
            return {
                'site_name': settings.site_name,
                'site_settings': settings
            }
        except Exception:
            return {
                'site_name': 'AI Roleplay',
                'site_settings': None
            }

    with app.app_context():
        db.create_all()
        # Инициализируем настройки сайта если их нет
        SiteSettings.get_settings()

    return app


if __name__ == '__main__':
    app = create_app()
    app.run(host='0.0.0.0', port=5100, debug=True)

import os

basedir = os.path.abspath(os.path.dirname(__file__))


class Config:
    SECRET_KEY = os.environ.get('SECRET_KEY') or 'super-secret-key-change-me-please'
    SQLALCHEMY_DATABASE_URI = 'sqlite:///' + os.path.join(basedir, 'instance', 'app.db')
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    UPLOAD_FOLDER = os.path.join(basedir, 'static', 'uploads')
    MAX_CONTENT_LENGTH = 10 * 1024 * 1024  # 10 MB макс размер загрузки
    ADMIN_USERNAME = 'dimasbotyara'
    DEFAULT_SITE_NAME = 'AI Roleplay'
    DEFAULT_LM_STUDIO_HOST = '127.0.0.1'
    DEFAULT_LM_STUDIO_PORT = 1234
    DEFAULT_GLOBAL_SYSTEM_PROMPT = 'Ты — ролплей-персонаж. Отвечай в стиле своего персонажа, будь креативным и интересным.'
    DEFAULT_TOKEN_LIMIT_PER_HOUR = 32000
    DEFAULT_CONTEXT_SIZE = 8000  # токенов

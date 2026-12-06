"""Поднимает приложение для Playwright (аудит п. 44).

Временная база + сид-данные + фейковый LM Studio в фоне.
Запускается самим Playwright (webServer в playwright.config.js):
    python tests/e2e/run_app.py --port 5111
"""
import argparse
import os
import sys
import tempfile
import threading

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from tests.fake_lm_studio import Handler  # noqa: E402


def seed(app):
    """Детерминированные данные для скриншотов и сценариев."""
    from datetime import datetime, timezone

    from PIL import Image

    from models import Character, Chat, Message, SiteSettings, User, db

    with app.app_context():
        settings = SiteSettings.get_settings()
        settings.site_name = 'botyaraRP E2E'
        settings.lm_studio_host = '127.0.0.1'
        settings.lm_studio_port = int(os.environ.get('E2E_LM_PORT', '12346'))
        settings.rp_model = 'demo-model'

        demo = User(username='demo', theme='dark')
        demo.set_password('demo-password-123')
        demo.is_admin = True
        owner = User(username='avatar-owner', theme='dark')
        owner.set_password('avatar-owner-password-123')
        reader = User(username='avatar-reader', theme='dark')
        reader.set_password('avatar-reader-password-123')
        db.session.add_all((demo, owner, reader))
        db.session.flush()

        fixed = datetime(2026, 1, 15, 12, 0, 0, tzinfo=timezone.utc)
        hero = Character(
            name='Алиса', creator_id=demo.id,
            first_message='Привет! Рада тебя видеть.',
            behavior='Дружелюбная и любопытная. Любит кофе и книги.',
            appearance='Тёмные волосы, зелёные глаза.',
            is_private=False, avatar_filename='public-e2e.png', created_at=fixed,
        )
        private_hero = Character(
            name='Приватный персонаж', creator_id=owner.id,
            behavior='Приватный тестовый персонаж.',
            is_private=True, avatar_filename='private-e2e.png', created_at=fixed,
        )
        db.session.add_all((hero, private_hero))
        db.session.flush()

        os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)
        Image.new('RGB', (12, 12), (20, 80, 140)).save(
            os.path.join(app.config['UPLOAD_FOLDER'], hero.avatar_filename), 'PNG')
        Image.new('RGB', (12, 12), (140, 80, 20)).save(
            os.path.join(app.config['UPLOAD_FOLDER'], private_hero.avatar_filename), 'PNG')

        chat = Chat(user_id=demo.id, character_id=hero.id, title='Тестовый чат', created_at=fixed)
        db.session.add(chat)
        db.session.flush()
        db.session.add(Message(chat_id=chat.id, role='assistant', content='Привет! Рада тебя видеть.',
                               is_greeting=True, created_at=fixed))
        db.session.add(Message(chat_id=chat.id, role='user', content='Расскажи о себе.', created_at=fixed))
        db.session.add(Message(chat_id=chat.id, role='assistant',
                               content='Я **Алиса**, демо-персонаж.\n\n- люблю кофе\n- читаю книги',
                               created_at=fixed))
        db.session.commit()
        return {'chat_id': chat.id, 'character_id': hero.id}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', type=int, default=5111)
    args = parser.parse_args()

    tmp = tempfile.mkdtemp(prefix='botyararp-e2e-')
    os.environ['DATABASE_URL'] = 'sqlite:///' + os.path.join(tmp, 'e2e.db')
    os.environ['SECRET_KEY'] = 'e2e-fixed-key'
    os.environ['E2E_LM_PORT'] = os.environ.get('E2E_LM_PORT', '12346')

    from http.server import ThreadingHTTPServer
    lm = ThreadingHTTPServer(('127.0.0.1', int(os.environ['E2E_LM_PORT'])), Handler)
    threading.Thread(target=lm.serve_forever, daemon=True, name='fake-lm-studio').start()

    from config import Config
    Config.UPLOAD_FOLDER = os.path.join(tmp, 'uploads')
    Config.LEGACY_UPLOAD_FOLDER = os.path.join(tmp, 'legacy-static', 'uploads')
    # admins.txt — во временную папку, demo в списке: файловый источник
    # прав не должен снимать админку с сид-пользователя.
    Config.ADMINS_FILE = os.path.join(tmp, 'admins.txt')
    with open(Config.ADMINS_FILE, 'w', encoding='utf-8') as f:
        f.write('demo\n')
    from app import create_app
    app = create_app()
    ids = seed(app)
    print(f'E2E app on 127.0.0.1:{args.port}, chat={ids["chat_id"]}, character={ids["character_id"]}', flush=True)
    app.run(host='127.0.0.1', port=args.port, threaded=True, debug=False, use_reloader=False)


if __name__ == '__main__':
    main()

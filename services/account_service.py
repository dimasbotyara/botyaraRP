"""Экспорт и удаление данных пользователя (PLAN.md, пункт 4).

Правила владения, на которых построены обе операции:

- Профиль, собственные персонажи и собственные чаты принадлежат пользователю.
- Чаты других пользователей с собственным персонажем принадлежат их авторам
  и не удаляются вместе с персонажем. Такой персонаж передаётся служебной
  «обезличенной» учётной записи (``deleted-xxxxxxxx``), которая не входит в
  систему; сам персонаж, его аватар и чужие чаты сохраняются. Приватность
  персонажа не меняется: если он был приватным, чужие чаты с ним остаются
  закрыты для обычного доступа (как и при обычной приватности), а
  администратор их по-прежнему видит.
- Персонажи без чужих чатов удаляются вместе с аватаром.
- Чаты пользователя с чужими персонажами удаляются вместе с сообщениями.
- Пароль, last_ip, права администратора, счётчики токенов и файлы чужих
  пользователей в экспорт не попадают.
- Администратор не может удалить свой аккаунт через интерфейс: сначала нужно
  снять права (admins.txt / CLI), иначе легко потерять доступ к сайту.
- Записи журнала активности сохраняются для безопасности, но отвязываются
  от удалённого пользователя (user_id = NULL). Текст записей не переписывается.
"""
import json
import os
import secrets
import shutil
import tempfile
import zipfile

from models import ActivityLog, Ban, Character, Chat, Message, User, db
from services.avatar_storage import avatar_path
from services.timeutils import iso_utc, utcnow

EXPORT_FORMAT = 'botyararp-account-export'
EXPORT_VERSION = 1
EXPORT_JSON_NAME = 'account.json'
EXPORT_AVATAR_DIR = 'avatars'
TOMBSTONE_PREFIX = 'deleted-'


class AccountDeletionError(ValueError):
    """Удаление запрещено; message — ключ перевода для ответа пользователю."""

    def __init__(self, key):
        super().__init__(key)
        self.key = key


def _messages_export(chat):
    """Сообщения чата в порядке создания; variant_of — индекс в этом же списке."""
    messages = Message.query.filter_by(chat_id=chat.id).order_by(
        Message.created_at, Message.id).all()
    index_by_id = {m.id: i for i, m in enumerate(messages)}
    result = []
    for m in messages:
        result.append({
            'role': m.role,
            'content': m.content,
            'rating': m.rating or 0,
            'is_cancelled': bool(m.is_cancelled),
            'is_greeting': bool(m.is_greeting),
            'variant_of': index_by_id.get(m.variant_of) if m.variant_of else None,
            'created_at': iso_utc(m.created_at) or None,
        })
    return result


def build_account_export(user, upload_folder):
    """Собирает ZIP с данными пользователя. Возвращает путь к файлу.

    Временная папка создаётся здесь; вызывающий код удаляет её после отправки
    (см. routes/account.py).
    """
    now = utcnow()
    work_dir = tempfile.mkdtemp(prefix='account-export-')
    zip_path = os.path.join(work_dir, f'botyararp-export-{user.id}-{now:%Y%m%d_%H%M%S}.zip')

    characters_payload = []
    avatar_files = []  # (path внутри архива, абсолютный путь)
    for char in Character.query.filter_by(creator_id=user.id).order_by(
            Character.created_at, Character.id).all():
        avatar_entry = None
        resolved = avatar_path(upload_folder, char.avatar_filename) if char.avatar_filename else None
        if resolved and os.path.isfile(resolved):
            avatar_entry = f'{EXPORT_AVATAR_DIR}/{char.avatar_filename}'
            avatar_files.append((avatar_entry, resolved))
        characters_payload.append({
            'name': char.name,
            'first_message': char.first_message or '',
            'behavior': char.behavior or '',
            'appearance': char.appearance or '',
            'is_private': bool(char.is_private),
            'created_at': iso_utc(char.created_at) or None,
            'avatar': avatar_entry,
        })

    chats_payload = []
    for chat in Chat.query.filter_by(user_id=user.id).order_by(Chat.created_at, Chat.id).all():
        character = db.session.get(Character, chat.character_id)
        is_own = bool(character and character.creator_id == user.id)
        # Чужой приватный персонаж (чат остался после смены приватности) не раскрываем.
        hidden = bool(character and not is_own and character.is_private)
        creator = db.session.get(User, character.creator_id) if character else None
        chats_payload.append({
            'title': chat.title or '',
            'character': {
                'name': None if hidden else (character.name if character else ''),
                # Чужой персонаж: только имя и логин автора, без его карточки.
                'creator': None if (hidden or is_own or not creator) else creator.username,
                'is_own': is_own,
            },
            'created_at': iso_utc(chat.created_at) or None,
            'updated_at': iso_utc(chat.updated_at) or None,
            'messages': _messages_export(chat),
        })

    document = {
        'format': EXPORT_FORMAT,
        'version': EXPORT_VERSION,
        'exported_at': iso_utc(now),
        'profile': {
            'username': user.username,
            'display_name': user.display_name or '',
            'show_name_to_ai': bool(user.show_name_to_ai),
            'personalization': user.personalization or '',
            'accent_color': user.accent_color,
            'theme': user.theme,
            'language': user.language,
            'created_at': iso_utc(user.created_at) or None,
        },
        'characters': characters_payload,
        'chats': chats_payload,
    }

    with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(EXPORT_JSON_NAME, json.dumps(document, ensure_ascii=False, indent=2))
        for entry, path in avatar_files:
            zf.write(path, entry)

    return zip_path


def _create_tombstone_user():
    """Служебная учётная запись для персонажей, оставшихся без автора.

    Пароль случайный и нигде не показывается, поэтому войти под ней нельзя.
    """
    username = None
    for _ in range(10):
        candidate = f'{TOMBSTONE_PREFIX}{secrets.token_hex(4)}'
        if not User.query.filter_by(username=candidate).first():
            username = candidate
            break
    if username is None:
        raise RuntimeError('не удалось подобрать имя служебной учётной записи')

    tombstone = User(
        username=username,
        display_name='[deleted]',
        show_name_to_ai=False,
        personalization='',
        is_admin=False,
        token_limit_per_hour=0,
        last_ip='',
    )
    tombstone.set_password(secrets.token_urlsafe(32))
    db.session.add(tombstone)
    db.session.flush()
    return tombstone


def delete_account(user, upload_folder):
    """Удаляет аккаунт по правилам из докстринга модуля.

    Все изменения БД выполняются одной транзакцией; файлы аватаров удаляются
    только после успешного коммита, чтобы не потерять их при откате.
    Возвращает статистику для журнала и тестов.
    """
    if user.is_admin:
        raise AccountDeletionError('error.account_delete_admin')

    user_id = user.id
    stats = {'chats_deleted': 0, 'characters_deleted': 0, 'characters_transferred': 0}

    # Собственные чаты (включая чаты с чужими персонажами) удаляем вместе с сообщениями.
    own_chats = Chat.query.filter_by(user_id=user_id).all()
    for chat in own_chats:
        Message.query.filter_by(chat_id=chat.id).delete(synchronize_session=False)
        db.session.delete(chat)
        stats['chats_deleted'] += 1
    db.session.flush()

    tombstone = None
    avatars_to_remove = []
    for character in Character.query.filter_by(creator_id=user_id).all():
        foreign_chats = Chat.query.filter_by(character_id=character.id).count()
        if foreign_chats:
            # Чужие чаты остаются — персонаж переходит служебной записи.
            if tombstone is None:
                tombstone = _create_tombstone_user()
            character.creator_id = tombstone.id
            stats['characters_transferred'] += 1
        else:
            if character.avatar_filename:
                avatars_to_remove.append(character.avatar_filename)
            db.session.delete(character)
            stats['characters_deleted'] += 1
    db.session.flush()

    # Ссылки на пользователя в служебных таблицах: отвязываем, а не удаляем.
    Ban.query.filter_by(user_id=user_id).update({'user_id': None}, synchronize_session=False)
    Ban.query.filter_by(banned_by=user_id).update({'banned_by': None}, synchronize_session=False)
    ActivityLog.query.filter_by(user_id=user_id).update({'user_id': None}, synchronize_session=False)

    db.session.delete(user)
    db.session.commit()

    for filename in avatars_to_remove:
        path = avatar_path(upload_folder, filename)
        if path and os.path.isfile(path):
            try:
                os.remove(path)
            except OSError:
                # Файл-сирота не критичен: БД уже согласована.
                pass

    return stats


def cleanup_export(path):
    """Удаляет временную папку экспорта."""
    shutil.rmtree(os.path.dirname(path), ignore_errors=True)

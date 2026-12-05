"""Загрузка чатов и сообщений с проверкой доступа текущего пользователя."""

from flask_login import current_user

from i18n import t
from models import Character, Chat, Message, db
from services.access import can_access_character


class ChatAccessError(Exception):
    """Отказ доступа к чату/сообщению — отдаётся как JSON."""

    def __init__(self, message, code=403):
        super().__init__(message)
        self.message = message
        self.code = code


def _load_chat(chat_id):
    """Чат текущего пользователя + проверка приватности персонажа.

    Приватность проверяется и для существующих чатов (аудит п. 3):
    если персонаж стал приватным, чужие чаты с ним закрываются.
    """
    chat = Chat.query.filter_by(id=chat_id, user_id=current_user.id).first()
    if not chat:
        raise ChatAccessError(t('error.chat_not_found'), 404)
    character = db.session.get(Character, chat.character_id)
    if not character:
        raise ChatAccessError(t('error.character_not_found'), 404)
    if not can_access_character(character):
        raise ChatAccessError(t('error.no_access_to_character'))
    return chat


def _load_message(message_id):
    message = db.session.get(Message, message_id)
    if not message:
        raise ChatAccessError(t('error.message_not_found'), 404)
    chat = db.session.get(Chat, message.chat_id)
    if not chat:
        raise ChatAccessError(t('error.chat_not_found'), 404)
    if chat.user_id != current_user.id:
        raise ChatAccessError(t('error.forbidden'))
    character = db.session.get(Character, chat.character_id)
    if character and not can_access_character(character):
        raise ChatAccessError(t('error.no_access_to_character'))
    return message, chat

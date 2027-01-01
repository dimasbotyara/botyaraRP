"""Создание чатов, группы вариантов ответов и актуальное использование токенов."""

from flask_login import current_user

from i18n import LANGUAGES, TRANSLATIONS, t
from models import Chat, Message, db
from services.placeholders import apply_placeholders


def _is_default_chat_title(title, chat_id):
    return not title or any(
        title == TRANSLATIONS[lang]['chat.default_title'].format(id=chat_id)
        for lang in LANGUAGES
    )


def _create_chat(character):
    """Новый чат с приветствием. Номер берётся из уникального id чата
    (аудит п. 17): count+1 мог повторяться после удаления."""
    new_chat = Chat(
        title='',
        user_id=current_user.id,
        character_id=character.id
    )
    db.session.add(new_chat)
    db.session.flush()
    new_chat.title = t('chat.default_title', id=new_chat.id)

    if character.first_message:
        # {{char}}/{{user}} подставляются один раз при создании чата:
        # сохранённое приветствие читается как обычный текст.
        user_name = current_user.get_display_name() if current_user.show_name_to_ai else ''
        greeting = apply_placeholders(character.first_message, character.name, user_name)
        db.session.add(Message(
            chat_id=new_chat.id,
            role='assistant',
            content=greeting,
            is_greeting=True,
        ))

    db.session.commit()
    return new_chat


def _resolve_variant_group(chat_id):
    """Группа последнего ответа для свайпов вариантов (план, этап 5).

    Возвращает словарь или None:
    - base_id — id основного варианта (variant_of = NULL);
    - message_id — id активного варианта (он и показан в истории);
    - count — сколько всего вариантов у этого хода;
    - index — 1-based позиция активного варианта.

    Активный вариант — последний по (created_at, id): он показывается в
    истории и уходит в контекст модели (см. active_variant_messages).
    Свайпы доступны только у последнего сообщения чата и только когда
    предыдущая реплика — игрок (иначе это приветствие).
    """
    messages = Message.query.filter_by(chat_id=chat_id).order_by(
        Message.created_at.asc(), Message.id.asc()).all()
    group = _variant_group_of_last(messages)
    if group is None:
        return None
    base_id, variants = group
    active = messages[-1]
    active_index = next((i for i, m in enumerate(variants) if m.id == active.id), 0)
    return {
        'base_id': base_id,
        'message_id': active.id,
        'count': len(variants),
        'index': active_index + 1,
    }


def _variant_group_of_last(messages):
    """Группа вариантов последнего ответа или None.

    ``messages`` — все сообщения чата по порядку (created_at, id).
    Группа уместна, только если последнее сообщение — ответ бота, а
    непосредственно перед группой вариантов (базой) идёт реплика игрока:
    приветствие без реплик регенерировать/свайпать нельзя.
    """
    if not messages or messages[-1].role != 'assistant':
        return None
    last = messages[-1]
    base_id = last.variant_of or last.id
    group_ids = [m.id for m in messages if m.id == base_id or m.variant_of == base_id]
    if not group_ids:
        return None
    first_index = next(i for i, m in enumerate(messages) if m.id == group_ids[0])
    if first_index == 0 or messages[first_index - 1].role != 'user':
        return None
    # Позиции вариантов («◀ i/n ▶») стабильны и задаются порядком создания
    # (id), а не временем переключения: активность хранится отдельно в
    # created_at и не двигает нумерацию.
    variants = sorted((m for m in messages if m.id in set(group_ids)), key=lambda m: m.id)
    return base_id, variants


def _active_variant_base(chat_id):
    """id основного варианта последнего ответа или None (без свайпа).

    Новый ответ модели получает и больший id, и более позднее created_at,
    поэтому автоматически становится активным — ничего удалять или
    сдвигать не нужно.
    """
    messages = Message.query.filter_by(chat_id=chat_id).order_by(
        Message.created_at.asc(), Message.id.asc()).all()
    group = _variant_group_of_last(messages)
    return group[0] if group else None


def _variant_group(message):
    """(база ответа, все варианты группы по порядку) для сообщения бота."""
    base_id = message.variant_of or message.id
    variants = Message.query.filter_by(chat_id=message.chat_id).filter(
        db.or_(Message.id == base_id, Message.variant_of == base_id)).all()
    # Активный вариант — последний по (created_at, id), как в
    # active_variant_messages и в шаблоне.
    variants.sort(key=lambda m: m.id)
    return base_id, variants


def detach_variant_children(message):
    """Готовит удаление сообщения, у которого есть варианты ответа.

    ``messages.variant_of`` — внешний ключ на ``messages.id`` без
    ON DELETE, поэтому удаление основного варианта (базы) с детьми
    падало с IntegrityError (HTTP 500). Вместо этого самый поздний
    (активный) вариант становится новой базой, остальные переводятся
    на него — группа и активный ответ сохраняются.

    Возвращает id нового основного варианта или None, если детей нет.
    """
    children = Message.query.filter_by(variant_of=message.id).order_by(
        Message.created_at.asc(), Message.id.asc()).all()
    if not children:
        return None
    new_base = children[-1]
    new_base.variant_of = None
    for child in children[:-1]:
        child.variant_of = new_base.id
    db.session.flush()
    return new_base.id


def _exact_usage_from_last(chat):
    """Токены последней генерации, если они ещё действительны (план, этап 5).

    Точное значение = prompt+completion последнего ответа модели: столько
    контекста занимает история целиком. Маркер действует, пока последнее
    сообщение чата — этот ответ (после нового хода игрока точных данных
    ещё нет, индикатор снова показывает оценку «≈»); правки и настройки,
    влияющие на промпт, сбрасывают маркеры через invalidate_token_usage.
    """
    last = Message.query.filter_by(chat_id=chat.id).order_by(
        Message.created_at.desc(), Message.id.desc()).first()
    if (last is not None and last.role == 'assistant' and not last.is_cancelled
            and last.prompt_tokens is not None and last.completion_tokens is not None):
        return {
            'prompt_tokens': last.prompt_tokens,
            'completion_tokens': last.completion_tokens,
            'used': last.prompt_tokens + last.completion_tokens,
        }
    return None

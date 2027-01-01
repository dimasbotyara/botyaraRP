import json
import uuid

from flask import Blueprint, Response, current_app, jsonify, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from i18n import get_locale, t
from models import (
    Character,
    Chat,
    Message,
    SiteSettings,
    User,
    chat_message_count_map,
    db,
    invalidate_token_usage,
)
from services.access import ban_guard, can_access_character
from services.chat_access import ChatAccessError, _load_chat, _load_message
from services.chat_generation import stream_body
from services.chat_history import (
    _active_variant_base,
    _create_chat,
    _exact_usage_from_last,
    _resolve_variant_group,
    _variant_group,
    _variant_group_of_last,
    detach_variant_children,
)
from services.chat_history import _is_default_chat_title as _is_default_chat_title
from services.llm_service import (
    active_variant_messages,
    build_messages,
    estimate_context_usage,
    estimate_tokens,
    generate_chat_title,
    stream_chat_completion,
)
from services.queue_service import generation_queue
from services.request_params import int_arg, json_object
from services.search import escape_like
from services.timeutils import iso_utc, utcnow

chat_bp = Blueprint('chat', __name__, url_prefix='/chat')

MAX_MESSAGE_LENGTH = 10000


@chat_bp.errorhandler(ChatAccessError)
def handle_chat_access_error(e):
    return jsonify({'error': e.message}), e.code


@chat_bp.route('/message/<int:message_id>/variant', methods=['POST'])
@login_required
def switch_variant(message_id):
    """Переключение между вариантами ответа (SwipeLeft/Right, план, этап 5).

    Сообщения не удаляются: клиент показывает «◀ i/n ▶», а активным
    считается вариант с самым поздним (created_at, id). Переключение —
    это перенос времени выбранного варианта в «сейчас»; в контекст
    модели попадает ровно один — активный.
    """
    denied = ban_guard()
    if denied:
        return denied
    message, chat = _load_message(message_id)
    if message.role != 'assistant':
        return jsonify({'error': t('error.cannot_regenerate')}), 400

    # Переключать можно только варианты последнего ответа: у более
    # ранних реплик «активность» не влияет на контекст и запутает UI.
    chat_messages = Message.query.filter_by(chat_id=chat.id).order_by(
        Message.created_at.asc(), Message.id.asc()).all()
    last = chat_messages[-1]
    if (last.role != 'assistant'
            or (last.variant_of or last.id) != (message.variant_of or message.id)):
        return jsonify({'error': t('error.cannot_switch_variant')}), 400

    base_id, variants = _variant_group(message)
    target = next((m for m in variants if m.id == message.id), None)
    if target is None:
        return jsonify({'error': t('error.message_not_found')}), 404

    # Переключение: выбранный вариант получает «сейчас», остальные
    # остаются в прошлом — активным считается самый поздний. Нумерация
    # («◀ i/n ▶») не меняется: позиции заданы порядком id.
    target.created_at = utcnow()
    chat.updated_at = utcnow()
    db.session.commit()

    base_id, variants = _variant_group(target)
    position = next(i for i, m in enumerate(variants) if m.id == target.id) + 1

    return jsonify({
        'success': True,
        'message_id': target.id,
        'content': target.content,
        'rating': target.rating,
        'is_cancelled': target.is_cancelled,
        'created_at': iso_utc(target.created_at),
        'variant': {'base_id': base_id, 'count': len(variants), 'index': position},
    })


@chat_bp.route('/context/<int:chat_id>')
@login_required
def context_usage(chat_id):
    """Индикатор заполнения контекста модели (план, этап 5).

    Возвращает использованные/доступные токены с той же логикой оценки,
    что и build_messages: system-промпт + история без приветствия и
    невыбранных вариантов. Поле exact — фактические токены последней
    генерации по данным модели (null, если их нет): percent считается
    от того значения, которое увидит пользователь.
    """
    chat = _load_chat(chat_id)
    character = db.session.get(Character, chat.character_id)
    settings = SiteSettings.get_settings()
    usage = estimate_context_usage(chat, character, settings)
    usage['exact'] = _exact_usage_from_last(chat)
    display_used = usage['exact']['used'] if usage['exact'] else usage['used']
    usage['percent'] = round(100 * display_used / max(1, usage['context_size']), 1)
    return jsonify(usage)


def _sse_error(message):
    def gen():
        yield f"data: {json.dumps({'error': message}, ensure_ascii=False)}\n\n"
        yield "data: [DONE]\n\n"
    return Response(gen(), mimetype='text/event-stream')


@chat_bp.route('/character/<int:character_id>')
@login_required
def character_chats(character_id):
    """Страница чатов с персонажем.

    GET больше не создаёт чаты (аудит п. 16): создание — только POST
    /chat/start или /chat/create. Без чатов показываем пустое состояние.
    """
    character = Character.query.get_or_404(character_id)

    if not can_access_character(character):
        return redirect(url_for('main.index'))

    chats = Chat.query.filter_by(
        user_id=current_user.id,
        character_id=character_id
    ).order_by(Chat.updated_at.desc()).all()

    active_chat = None
    messages = []
    if chats:
        active_chat_id = int_arg('chat_id')
        if active_chat_id:
            active_chat = Chat.query.filter_by(
                id=active_chat_id, user_id=current_user.id, character_id=character_id).first()
        if not active_chat:
            active_chat = chats[0]
        messages = active_variant_messages(Message.query.filter_by(
            chat_id=active_chat.id).order_by(
            Message.created_at.asc(), Message.id.asc()).all())

    settings = SiteSettings.get_settings()
    # Счётчики сообщений — одним запросом на весь сайдбар (был N+1).
    chat_counts = chat_message_count_map(c.id for c in chats)

    # Регенерация пересоздаёт только ПОСЛЕДНИЙ ответ бота, поэтому кнопка
    # показывается лишь у него и только если в чате есть реплики игрока
    # (одиночное приветствие регенерировать нельзя).
    regenerate_message_id = None
    if messages:
        last = messages[-1]
        if last.role == 'assistant' and any(m.role == 'user' for m in messages):
            regenerate_message_id = last.id

    # Свайпы «◀ i/n ▶» — только когда у последнего ответа есть варианты.
    swipe = None
    if active_chat:
        group = _resolve_variant_group(active_chat.id)
        if group and group['count'] > 1:
            swipe = group

    return render_template('chat/chat.html',
                           character=character,
                           chats=chats,
                           chat_counts=chat_counts,
                           active_chat=active_chat,
                           messages=messages,
                           regenerate_message_id=regenerate_message_id,
                           swipe=swipe,
                           settings=settings)


@chat_bp.route('/start/<int:character_id>', methods=['POST'])
@login_required
def start_chat(character_id):
    """Создание чата из пустого состояния страницы (форма, POST)."""
    denied = ban_guard(json=False)
    if denied:
        return denied
    character = Character.query.get_or_404(character_id)
    if not can_access_character(character):
        return redirect(url_for('main.index'))
    new_chat = _create_chat(character)
    return redirect(url_for('chat.character_chats', character_id=character_id, chat_id=new_chat.id))


@chat_bp.route('/create/<int:character_id>', methods=['POST'])
@login_required
def create_chat(character_id):
    denied = ban_guard()
    if denied:
        return denied
    character = Character.query.get_or_404(character_id)

    if not can_access_character(character):
        return jsonify({'error': t('error.no_access_to_character')}), 403

    new_chat = _create_chat(character)
    return jsonify({'success': True, 'chat_id': new_chat.id})


@chat_bp.route('/delete/<int:chat_id>', methods=['POST'])
@login_required
def delete_chat(chat_id):
    denied = ban_guard()
    if denied:
        return denied
    chat = _load_chat(chat_id)
    Message.query.filter_by(chat_id=chat.id).delete()
    db.session.delete(chat)
    db.session.commit()
    return jsonify({'success': True})


@chat_bp.route('/rename/<int:chat_id>', methods=['POST'])
@login_required
def rename_chat(chat_id):
    denied = ban_guard()
    if denied:
        return denied
    chat = _load_chat(chat_id)
    data = json_object()
    new_title = str(data.get('title', '')).strip()
    if new_title:
        chat.title = new_title[:200]
        db.session.commit()
    return jsonify({'success': True})


@chat_bp.route('/send/<int:chat_id>', methods=['POST'])
@login_required
def send_message(chat_id):
    denied = ban_guard()
    if denied:
        return denied
    chat = _load_chat(chat_id)
    data = json_object()
    user_message = str(data.get('message', '')).strip()

    if not user_message:
        return jsonify({'error': t('error.empty_message')}), 400
    if len(user_message) > MAX_MESSAGE_LENGTH:
        return jsonify({'error': t('error.message_too_long')}), 400

    if not current_user.check_token_limit():
        return jsonify({'error': t('error.token_limit')}), 429

    msg = Message(
        chat_id=chat.id,
        role='user',
        content=user_message
    )
    db.session.add(msg)
    chat.updated_at = utcnow()
    db.session.commit()

    return jsonify({
        'success': True,
        'message_id': msg.id,
        'created_at': iso_utc(msg.created_at),
    })


@chat_bp.route('/generate/<int:chat_id>')
@login_required
def generate_stream(chat_id):
    """SSE endpoint — потоковая генерация."""

    # Собираем все данные ДО начала стрима
    try:
        chat = _load_chat(chat_id)
    except ChatAccessError as e:
        return _sse_error(e.message)

    character = db.session.get(Character, chat.character_id)
    settings = SiteSettings.get_settings()
    user = db.session.get(User, current_user.id)

    if user.is_banned() or not user.check_token_limit():
        error = t('error.account_banned') if user.is_banned() else t('error.token_limit')
        return _sse_error(error)

    if not settings.rp_model:
        return _sse_error(t('error.model_not_selected'))

    # Строим сообщения для LLM
    try:
        llm_messages, total_tokens = build_messages(chat, user, character, settings)
    except Exception as e:
        return _sse_error(t('error.prompt_build', error=e))

    # Сохраняем нужные данные в переменные (чтобы не обращаться к БД в стриме).
    # Объект приложения сохраняем ДО создания генератора (аудит п. 2):
    # после закрытия запроса current_app внутри генератора недоступен.
    app = current_app._get_current_object()
    rp_model = settings.rp_model
    max_response_tokens = settings.max_response_tokens or 2048
    temperature = settings.temperature if settings.temperature is not None else 0.8
    top_p = settings.top_p
    chat_id_val = chat.id
    user_id_val = user.id
    chat_title = chat.title
    char_first_message = character.first_message or ''
    # Язык системного промпта фиксируем ДО старта стрима: внутри генератора
    # нет запроса, а значит cookie/Accept-Language недоступны.
    prompt_lang = get_locale()
    token_limit_enabled = bool(current_app.config.get('TOKEN_LIMIT_ENABLED', False))
    last_msg = Message.query.filter_by(chat_id=chat.id).order_by(
        Message.created_at.desc(), Message.id.desc()).first()
    pending_user_tokens = (
        estimate_tokens(last_msg.content)
        if token_limit_enabled and last_msg and last_msg.role == 'user'
        else 0
    )

    task_id = f"{user_id_val}_{chat_id_val}_{uuid.uuid4().hex[:8]}"

    # waitress не прерывает генератор при обрыве клиента сам, но даёт
    # функцию проверки соединения — используем её для ранней остановки
    # LLM и сохранения частичного ответа (аудит п. 11).
    client_disconnected = request.environ.get('waitress.client_disconnected')

    def stream():
        # Весь генератор живёт в явном контексте приложения: current_app
        # запроса к моменту стрима уже недоступен (аудит п. 2).
        with app.app_context():
            # Прогреваем кеш настроек и сразу отпускаем соединение с БД,
            # чтобы не держать SQLite-транзакцию открытой весь стрим.
            SiteSettings.get_settings()
            db.session.remove()
            yield from stream_body(app, task_id, llm_messages, rp_model,
                                    max_response_tokens, chat_id_val,
                                    user_id_val, chat_title, char_first_message,
                                    client_disconnected, token_limit_enabled,
                                    pending_user_tokens, prompt_lang,
                                    temperature, top_p,
                                    stream_chat_completion=stream_chat_completion,
                                    generate_chat_title=generate_chat_title)


    # Без hop-by-hop заголовка Connection: WSGI-серверы (waitress)
    # запрещают его приложению (PEP 3333).
    return Response(stream(), mimetype='text/event-stream',
                    headers={
                        'Cache-Control': 'no-cache',
                        'X-Accel-Buffering': 'no',
                    })


@chat_bp.route('/cancel/<int:chat_id>', methods=['POST'])
@login_required
def cancel_generation(chat_id):
    task_prefix = f"{current_user.id}_{chat_id}_"
    if generation_queue.cancel_by_prefix(task_prefix):
        return jsonify({'success': True})
    return jsonify({'error': t('error.generation_not_found')}), 404


@chat_bp.route('/message/<int:message_id>/rate', methods=['POST'])
@login_required
def rate_message(message_id):
    denied = ban_guard()
    if denied:
        return denied
    message, chat = _load_message(message_id)

    if message.role != 'assistant':
        return jsonify({'error': t('error.rate_only_bot')}), 400

    data = json_object()
    action = data.get('action')

    if action == 'like':
        message.rating = 1
    elif action == 'dislike':
        message.rating = -1
    elif action == 'reset':
        message.rating = 0
    else:
        return jsonify({'error': t('error.invalid_action')}), 400

    db.session.commit()
    return jsonify({'success': True, 'rating': message.rating})


@chat_bp.route('/message/<int:message_id>/edit', methods=['POST'])
@login_required
def edit_message(message_id):
    denied = ban_guard()
    if denied:
        return denied
    message, chat = _load_message(message_id)

    data = json_object()
    new_content = str(data.get('content', '')).strip()

    if not new_content:
        return jsonify({'error': t('error.empty_message')}), 400
    if len(new_content) > MAX_MESSAGE_LENGTH:
        return jsonify({'error': t('error.message_too_long')}), 400

    chat.updated_at = utcnow()
    message.content = new_content
    # Содержимое истории изменилось — токены последней генерации
    # больше не описывают текущий промпт (план, этап 5).
    invalidate_token_usage(chat_id=chat.id)
    db.session.commit()

    needs_regeneration = (message.role == 'user')

    return jsonify({
        'success': True,
        'needs_regeneration': needs_regeneration
    })


@chat_bp.route('/message/<int:message_id>/delete', methods=['POST'])
@login_required
def delete_message(message_id):
    denied = ban_guard()
    if denied:
        return denied
    message, chat = _load_message(message_id)

    # Варианты ответа ссылаются на базу через messages.variant_of (FK на
    # messages.id), поэтому удаление базы с «детьми» падало IntegrityError
    # (HTTP 500): активный вариант становится новой базой, остальные
    # переводятся на него — группа и выбранный ответ сохраняются.
    detach_variant_children(message)
    db.session.delete(message)
    chat.updated_at = utcnow()
    # История изменилась — маркеры точных токенов устарели (план, этап 5).
    invalidate_token_usage(chat_id=chat.id)
    db.session.commit()

    return jsonify({'success': True})


@chat_bp.route('/regenerate/<int:chat_id>', methods=['POST'])
@login_required
def regenerate_last(chat_id):
    """Готовит регенерацию последнего ответа — без удаления истории.

    Начиная с этапа 5 плана старый ответ НЕ удаляется: он становится
    основным вариантом (variant_of = NULL), а новая генерация добавит
    вариант с variant_of = <id основного>. Если последнее сообщение —
    реплика игрока (генерация не удалась), просто начинаем генерацию.

    Ответ содержит:
    - deleted_message_id — id основного варианта, который сейчас виден
      (для обратной совместимости старый ключ сохранён);
    - variant_base_id / variant_count — группа вариантов для свайпов.
    """
    denied = ban_guard()
    if denied:
        return denied
    chat = _load_chat(chat_id)

    if not current_user.check_token_limit():
        return jsonify({'error': t('error.token_limit')}), 429

    settings = SiteSettings.get_settings()
    if not settings.rp_model:
        return jsonify({'error': t('error.model_not_selected')}), 400

    messages = Message.query.filter_by(chat_id=chat_id).order_by(
        Message.created_at.asc(), Message.id.asc()).all()
    if not messages or not any(msg.role == 'user' for msg in messages):
        return jsonify({'error': t('error.send_message_first')}), 400

    last = messages[-1]
    if last.role == 'assistant':
        # Приветствие (ответ без реплики игрока перед ним) не трогаем.
        if _variant_group_of_last(messages) is None:
            return jsonify({'error': t('error.cannot_regenerate')}), 400
        base_id = _active_variant_base(chat_id) or last.id
        chat.updated_at = utcnow()
        db.session.commit()
        swipe = _resolve_variant_group(chat_id)
        return jsonify({
            'success': True,
            'deleted_message_id': last.id,
            'variant_base_id': base_id,
            'variant_count': swipe['count'] if swipe else 1,
        })
    if last.role != 'user':
        return jsonify({'error': t('error.cannot_regenerate')}), 400

    return jsonify({'success': True, 'deleted_message_id': None})


@chat_bp.route('/messages/<int:chat_id>')
@login_required
def get_messages(chat_id):
    chat = _load_chat(chat_id)
    messages = Message.query.filter_by(chat_id=chat.id).order_by(
        Message.created_at.asc(), Message.id.asc()).all()

    active = {m.id for m in active_variant_messages(messages)}
    result = []
    for msg in messages:
        result.append({
            'id': msg.id,
            'role': msg.role,
            'content': msg.content,
            'rating': msg.rating,
            'is_cancelled': msg.is_cancelled,
            'is_greeting': msg.is_greeting,
            'variant_of': msg.variant_of,
            'active': msg.id in active,
            'created_at': iso_utc(msg.created_at)
        })

    return jsonify(result)


@chat_bp.route('/search_chats/<int:character_id>')
@login_required
def search_chats(character_id):
    query = request.args.get('q', '').strip()

    chats = Chat.query.filter_by(
        user_id=current_user.id,
        character_id=character_id
    )

    if query:
        chats = chats.filter(Chat.title.ilike(f'%{escape_like(query)}%', escape='\\'))

    chats = chats.order_by(Chat.updated_at.desc()).all()
    counts = chat_message_count_map(c.id for c in chats)

    result = []
    for chat in chats:
        result.append({
            'id': chat.id,
            'title': chat.title or t('chat.default_title', id=chat.id),
            'message_count': counts.get(chat.id, 0),
            'updated_at': iso_utc(chat.updated_at),
        })

    return jsonify(result)

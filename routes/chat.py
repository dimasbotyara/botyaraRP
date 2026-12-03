import json
import uuid
import threading
from flask import Blueprint, render_template, request, jsonify, Response, redirect, url_for, stream_with_context
from flask_login import login_required, current_user
from models import db, Character, Chat, Message, SiteSettings, User
from services.llm_service import build_messages, stream_chat_completion, generate_chat_title, estimate_tokens
from services.queue_service import generation_queue
from datetime import datetime

chat_bp = Blueprint('chat', __name__, url_prefix='/chat')


@chat_bp.route('/character/<int:character_id>')
@login_required
def character_chats(character_id):
    """Страница чатов с персонажем."""
    character = Character.query.get_or_404(character_id)

    if character.is_private and character.creator_id != current_user.id and not current_user.is_admin:
        return redirect(url_for('main.index'))

    chats = Chat.query.filter_by(
        user_id=current_user.id,
        character_id=character_id
    ).order_by(Chat.updated_at.desc()).all()

    if not chats:
        new_chat = Chat(
            title='',
            user_id=current_user.id,
            character_id=character_id
        )
        db.session.add(new_chat)
        db.session.commit()

        if character.first_message:
            first_msg = Message(
                chat_id=new_chat.id,
                role='assistant',
                content=character.first_message
            )
            db.session.add(first_msg)
            db.session.commit()

        chats = [new_chat]

    active_chat_id = request.args.get('chat_id', type=int)
    if active_chat_id:
        active_chat = Chat.query.filter_by(id=active_chat_id, user_id=current_user.id, character_id=character_id).first()
        if not active_chat:
            active_chat = chats[0]
    else:
        active_chat = chats[0]

    messages = Message.query.filter_by(chat_id=active_chat.id).order_by(Message.created_at.asc()).all()
    settings = SiteSettings.get_settings()

    return render_template('chat/chat.html',
                           character=character,
                           chats=chats,
                           active_chat=active_chat,
                           messages=messages,
                           settings=settings)


@chat_bp.route('/create/<int:character_id>', methods=['POST'])
@login_required
def create_chat(character_id):
    character = Character.query.get_or_404(character_id)

    if character.is_private and character.creator_id != current_user.id and not current_user.is_admin:
        return jsonify({'error': 'Нет доступа к персонажу'}), 403

    existing_count = Chat.query.filter_by(
        user_id=current_user.id,
        character_id=character_id
    ).count()

    new_chat = Chat(
        title=f'Чат №{existing_count + 1}',
        user_id=current_user.id,
        character_id=character_id
    )
    db.session.add(new_chat)
    db.session.commit()

    if character.first_message:
        first_msg = Message(
            chat_id=new_chat.id,
            role='assistant',
            content=character.first_message
        )
        db.session.add(first_msg)
        db.session.commit()

    return jsonify({'success': True, 'chat_id': new_chat.id})


@chat_bp.route('/delete/<int:chat_id>', methods=['POST'])
@login_required
def delete_chat(chat_id):
    chat = Chat.query.filter_by(id=chat_id, user_id=current_user.id).first_or_404()
    Message.query.filter_by(chat_id=chat.id).delete()
    db.session.delete(chat)
    db.session.commit()
    return jsonify({'success': True})


@chat_bp.route('/rename/<int:chat_id>', methods=['POST'])
@login_required
def rename_chat(chat_id):
    chat = Chat.query.filter_by(id=chat_id, user_id=current_user.id).first_or_404()
    data = request.get_json()
    new_title = data.get('title', '').strip()
    if new_title:
        chat.title = new_title[:200]
        db.session.commit()
    return jsonify({'success': True})


@chat_bp.route('/send/<int:chat_id>', methods=['POST'])
@login_required
def send_message(chat_id):
    chat = Chat.query.filter_by(id=chat_id, user_id=current_user.id).first_or_404()
    data = request.get_json()
    user_message = data.get('message', '').strip()

    if not user_message:
        return jsonify({'error': 'Пустое сообщение'}), 400

    if not current_user.check_token_limit():
        return jsonify({'error': 'Превышен лимит токенов в час. Подождите.'}), 429

    active_ban = current_user.is_banned()
    if active_ban:
        return jsonify({'error': 'Ваш аккаунт заблокирован'}), 403

    msg = Message(
        chat_id=chat.id,
        role='user',
        content=user_message
    )
    db.session.add(msg)
    chat.updated_at = datetime.utcnow()
    db.session.commit()

    user_tokens = estimate_tokens(user_message)
    current_user.use_tokens(user_tokens)

    return jsonify({
        'success': True,
        'message_id': msg.id,
    })


@chat_bp.route('/generate/<int:chat_id>')
@login_required
def generate_stream(chat_id):
    """SSE endpoint — потоковая генерация."""

    # Собираем все данные ДО начала стрима
    chat = Chat.query.filter_by(id=chat_id, user_id=current_user.id).first()
    if not chat:
        def err():
            yield f"data: {json.dumps({'error': 'Чат не найден'})}\n\n"
            yield "data: [DONE]\n\n"
        return Response(err(), mimetype='text/event-stream')

    character = Character.query.get(chat.character_id)
    settings = SiteSettings.get_settings()
    user = User.query.get(current_user.id)

    if user.is_banned() or not user.check_token_limit():
        error = 'Ваш аккаунт заблокирован' if user.is_banned() else 'Превышен лимит токенов в час. Подождите.'
        def err():
            yield f"data: {json.dumps({'error': error})}\n\n"
            yield "data: [DONE]\n\n"
        return Response(err(), mimetype='text/event-stream')

    if not settings.rp_model:
        def err():
            yield f"data: {json.dumps({'error': 'Модель не выбрана. Обратитесь к администратору.'})}\n\n"
            yield "data: [DONE]\n\n"
        return Response(err(), mimetype='text/event-stream')

    # Строим сообщения для LLM
    try:
        llm_messages, total_tokens = build_messages(chat, user, character, settings)
    except Exception as e:
        error_message = f'Ошибка построения промпта: {e}'
        def err():
            yield f"data: {json.dumps({'error': error_message})}\n\n"
            yield "data: [DONE]\n\n"
        return Response(err(), mimetype='text/event-stream')

    # Сохраняем нужные данные в переменные (чтобы не обращаться к БД в стриме)
    rp_model = settings.rp_model
    chat_id_val = chat.id
    user_id_val = user.id
    chat_title = chat.title
    char_first_message = character.first_message or ''

    task_id = f"{user_id_val}_{chat_id_val}_{uuid.uuid4().hex[:8]}"

    def stream():
        ready_event, cancel_flag = generation_queue.enqueue(task_id)

        try:
            position = generation_queue.get_position(task_id)
            if position > 0:
                yield f"data: {json.dumps({'queue_position': position})}\n\n"

            while not ready_event.is_set():
                if cancel_flag.is_set():
                    yield f"data: {json.dumps({'cancelled': True})}\n\n"
                    return
                position = generation_queue.get_position(task_id)
                yield f"data: {json.dumps({'queue_position': position})}\n\n"
                ready_event.wait(timeout=1)

            if cancel_flag.is_set():
                yield f"data: {json.dumps({'cancelled': True})}\n\n"
                return
            full_response = ""

            for chunk in stream_chat_completion(llm_messages, rp_model, cancel_flag):
                if cancel_flag.is_set():
                    full_response += "\n\n**⚠️ Генерация отменена.**"
                    yield f"data: {json.dumps({'chunk': chr(10) + chr(10) + '**⚠️ Генерация отменена.**'})}\n\n"
                    break
                full_response += chunk
                yield f"data: {json.dumps({'chunk': chunk})}\n\n"

            # Сохраняем в БД — используем app context
            from flask import current_app
            app = current_app._get_current_object()

            with app.app_context():
                if full_response:
                    bot_msg = Message(
                        chat_id=chat_id_val,
                        role='assistant',
                        content=full_response,
                        is_cancelled=cancel_flag.is_set()
                    )
                    db.session.add(bot_msg)

                    chat_obj = Chat.query.get(chat_id_val)
                    if chat_obj:
                        chat_obj.updated_at = datetime.utcnow()

                    db.session.commit()

                    # Токены
                    response_tokens = estimate_tokens(full_response)
                    user_obj = User.query.get(user_id_val)
                    if user_obj:
                        user_obj.use_tokens(response_tokens)

                    yield f"data: {json.dumps({'done': True, 'message_id': bot_msg.id})}\n\n"

                    # Генерируем название чата если нужно
                    if not chat_title or chat_title.startswith('Чат №'):
                        user_msg = Message.query.filter_by(
                            chat_id=chat_id_val, role='user'
                        ).order_by(Message.created_at.asc()).first()

                        bot_first = char_first_message or full_response[:200]

                        if user_msg:
                            try:
                                title = generate_chat_title(
                                    user_msg.content[:200],
                                    bot_first[:200],
                                    rp_model
                                )
                                if title:
                                    chat_obj2 = Chat.query.get(chat_id_val)
                                    if chat_obj2:
                                        chat_obj2.title = title
                                        db.session.commit()
                                    yield f"data: {json.dumps({'new_title': title})}\n\n"
                            except Exception as e:
                                print(f"Ошибка генерации названия: {e}")

        except Exception as e:
            yield f"data: {json.dumps({'error': str(e)})}\n\n"
        finally:
            generation_queue.dequeue(task_id)
        yield "data: [DONE]\n\n"

    return Response(stream_with_context(stream()), mimetype='text/event-stream',
                    headers={
                        'Cache-Control': 'no-cache',
                        'X-Accel-Buffering': 'no',
                        'Connection': 'keep-alive',
                    })


@chat_bp.route('/cancel/<int:chat_id>', methods=['POST'])
@login_required
def cancel_generation(chat_id):
    task_prefix = f"{current_user.id}_{chat_id}_"
    if generation_queue.cancel_by_prefix(task_prefix):
        return jsonify({'success': True})
    return jsonify({'error': 'Генерация не найдена'}), 404


@chat_bp.route('/message/<int:message_id>/rate', methods=['POST'])
@login_required
def rate_message(message_id):
    message = Message.query.get_or_404(message_id)
    chat = Chat.query.get_or_404(message.chat_id)

    if chat.user_id != current_user.id:
        return jsonify({'error': 'Нет прав'}), 403

    if message.role != 'assistant':
        return jsonify({'error': 'Можно оценивать только сообщения бота'}), 400

    data = request.get_json()
    action = data.get('action')

    if action == 'like':
        message.rating = 1
    elif action == 'dislike':
        message.rating = -1
    elif action == 'reset':
        message.rating = 0
    else:
        return jsonify({'error': 'Неверное действие'}), 400

    db.session.commit()
    return jsonify({'success': True, 'rating': message.rating})


@chat_bp.route('/message/<int:message_id>/edit', methods=['POST'])
@login_required
def edit_message(message_id):
    message = Message.query.get_or_404(message_id)
    chat = Chat.query.get_or_404(message.chat_id)

    if chat.user_id != current_user.id:
        return jsonify({'error': 'Нет прав'}), 403

    data = request.get_json()
    new_content = data.get('content', '').strip()

    if not new_content:
        return jsonify({'error': 'Пустое сообщение'}), 400
    if len(new_content) > 10000:
        return jsonify({'error': 'Сообщение слишком длинное'}), 400

    chat.updated_at = datetime.utcnow()
    message.content = new_content
    db.session.commit()

    needs_regeneration = (message.role == 'user')

    return jsonify({
        'success': True,
        'needs_regeneration': needs_regeneration
    })


@chat_bp.route('/message/<int:message_id>/delete', methods=['POST'])
@login_required
def delete_message(message_id):
    message = Message.query.get_or_404(message_id)
    chat = Chat.query.get_or_404(message.chat_id)

    if chat.user_id != current_user.id:
        return jsonify({'error': 'Нет прав'}), 403

    db.session.delete(message)
    chat.updated_at = datetime.utcnow()
    db.session.commit()

    return jsonify({'success': True})


@chat_bp.route('/regenerate/<int:chat_id>', methods=['POST'])
@login_required
def regenerate_last(chat_id):
    chat = Chat.query.filter_by(id=chat_id, user_id=current_user.id).first_or_404()

    if current_user.is_banned():
        return jsonify({'error': 'Ваш аккаунт заблокирован'}), 403
    if not current_user.check_token_limit():
        return jsonify({'error': 'Превышен лимит токенов в час. Подождите.'}), 429

    messages = Message.query.filter_by(chat_id=chat_id).order_by(
        Message.created_at.asc(), Message.id.asc()).all()
    if not messages or not any(msg.role == 'user' for msg in messages):
        return jsonify({'error': 'Сначала отправьте сообщение персонажу'}), 400

    last = messages[-1]
    deleted_id = None
    if last.role == 'assistant':
        deleted_id = last.id
        db.session.delete(last)
        chat.updated_at = datetime.utcnow()
        db.session.commit()
    elif last.role != 'user':
        return jsonify({'error': 'Невозможно регенерировать это сообщение'}), 400

    return jsonify({'success': True, 'deleted_message_id': deleted_id})


@chat_bp.route('/messages/<int:chat_id>')
@login_required
def get_messages(chat_id):
    chat = Chat.query.filter_by(id=chat_id, user_id=current_user.id).first_or_404()
    messages = Message.query.filter_by(chat_id=chat.id).order_by(Message.created_at.asc()).all()

    result = []
    for msg in messages:
        result.append({
            'id': msg.id,
            'role': msg.role,
            'content': msg.content,
            'rating': msg.rating,
            'is_cancelled': msg.is_cancelled,
            'created_at': msg.created_at.isoformat()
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
        chats = chats.filter(Chat.title.ilike(f'%{query}%'))

    chats = chats.order_by(Chat.updated_at.desc()).all()

    result = []
    for chat in chats:
        result.append({
            'id': chat.id,
            'title': chat.title or f'Чат #{chat.id}',
            'message_count': chat.message_count,
            'updated_at': chat.updated_at.isoformat() if chat.updated_at else ''
        })

    return jsonify(result)

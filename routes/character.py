import os
import uuid
from flask import Blueprint, render_template, redirect, url_for, request, jsonify, current_app
from flask_login import login_required, current_user
from models import db, Character, SiteSettings
from forms import CharacterForm
from PIL import Image
from services.log_service import log_activity

character_bp = Blueprint('character', __name__, url_prefix='/character')


def save_avatar(file):
    """Сохраняет аватарку, ресайзит до 512x512, возвращает имя файла."""
    if not file:
        return ''

    ext = os.path.splitext(file.filename)[1].lower()
    if ext not in ('.jpg', '.jpeg', '.png', '.gif', '.webp'):
        return ''

    filename = f"{uuid.uuid4().hex}{ext}"
    filepath = os.path.join(current_app.config['UPLOAD_FOLDER'], filename)

    # Сохраняем оригинал
    file.save(filepath)

    # Ресайзим
    try:
        with Image.open(filepath) as img:
            # Конвертируем в RGB если нужно (для JPEG)
            if img.mode in ('RGBA', 'P') and ext in ('.jpg', '.jpeg'):
                img = img.convert('RGB')

            # Ресайзим с сохранением пропорций, потом кропим до квадрата
            size = 512
            width, height = img.size
            min_dim = min(width, height)
            left = (width - min_dim) // 2
            top = (height - min_dim) // 2
            right = left + min_dim
            bottom = top + min_dim
            img = img.crop((left, top, right, bottom))
            img = img.resize((size, size), Image.LANCZOS)

            # Сохраняем
            if ext == '.webp':
                img.save(filepath, 'WEBP', quality=90)
            elif ext in ('.jpg', '.jpeg'):
                img.save(filepath, 'JPEG', quality=90)
            elif ext == '.png':
                img.save(filepath, 'PNG')
            elif ext == '.gif':
                img.save(filepath, 'GIF')
    except Exception as e:
        print(f"Ошибка ресайза: {e}")

    return filename


def delete_avatar(filename):
    """Удаляет файл аватарки."""
    if filename:
        filepath = os.path.join(current_app.config['UPLOAD_FOLDER'], filename)
        if os.path.exists(filepath):
            try:
                os.remove(filepath)
            except Exception as e:
                print(f"Ошибка удаления аватара: {e}")


@character_bp.route('/create', methods=['GET', 'POST'])
@login_required
def create():
    form = CharacterForm()
    settings = SiteSettings.get_settings()

    if form.validate_on_submit():
        avatar_filename = ''
        if form.avatar.data:
            avatar_filename = save_avatar(form.avatar.data)

        character = Character(
            name=form.name.data.strip(),
            avatar_filename=avatar_filename,
            first_message=form.first_message.data.strip() if form.first_message.data else '',
            behavior=form.behavior.data.strip() if form.behavior.data else '',
            appearance=form.appearance.data.strip() if form.appearance.data else '',
            is_private=form.is_private.data,
            creator_id=current_user.id
        )

        db.session.add(character)
        db.session.commit()
        log_activity(f'Создан персонаж: {character.name}', level='action', category='character')

        return redirect(url_for('main.index'))

    return render_template('character/create.html', form=form, settings=settings, editing=False)


@character_bp.route('/edit/<int:character_id>', methods=['GET', 'POST'])
@login_required
def edit(character_id):
    character = Character.query.get_or_404(character_id)

    # Только создатель или админ может редактировать
    if character.creator_id != current_user.id and not current_user.is_admin:
        return redirect(url_for('main.index'))

    form = CharacterForm(obj=character)
    settings = SiteSettings.get_settings()

    if form.validate_on_submit():
        character.name = form.name.data.strip()
        character.first_message = form.first_message.data.strip() if form.first_message.data else ''
        character.behavior = form.behavior.data.strip() if form.behavior.data else ''
        character.appearance = form.appearance.data.strip() if form.appearance.data else ''
        character.is_private = form.is_private.data

        # Обновляем аватарку если загружена новая
        if form.avatar.data:
            # Удаляем старую
            delete_avatar(character.avatar_filename)
            character.avatar_filename = save_avatar(form.avatar.data)

        db.session.commit()
        return redirect(url_for('main.index'))

    return render_template('character/create.html', form=form, character=character, settings=settings, editing=True)


@character_bp.route('/delete/<int:character_id>', methods=['POST'])
@login_required
def delete(character_id):
    character = Character.query.get_or_404(character_id)

    # Только создатель или админ может удалить
    if character.creator_id != current_user.id and not current_user.is_admin:
        return jsonify({'error': 'Нет прав'}), 403

    # Удаляем аватарку
    delete_avatar(character.avatar_filename)

    # Удаляем все чаты и сообщения этого персонажа
    from models import Chat, Message
    for chat in character.chats:
        Message.query.filter_by(chat_id=chat.id).delete()
        db.session.delete(chat)

    db.session.delete(character)
    db.session.commit()
    log_activity(f'Удалён персонаж: {character.name}', level='action', category='character')

    return jsonify({'success': True})


@character_bp.route('/generate_appearance/<int:character_id>', methods=['POST'])
@login_required
def generate_appearance(character_id):
    """Генерирует описание внешности через Vision модель."""
    character = Character.query.get_or_404(character_id)

    # Только создатель или админ
    if character.creator_id != current_user.id and not current_user.is_admin:
        return jsonify({'error': 'Нет прав'}), 403

    if not character.avatar_filename:
        return jsonify({'error': 'Сначала загрузите аватарку'}), 400

    settings = SiteSettings.get_settings()
    if not settings.vision_enabled or not settings.vision_model:
        return jsonify({'error': 'Vision модель не настроена'}), 400

    image_path = os.path.join(current_app.config['UPLOAD_FOLDER'], character.avatar_filename)
    if not os.path.exists(image_path):
        return jsonify({'error': 'Файл аватарки не найден'}), 404

    from services.vision_service import generate_appearance_description
    success, result = generate_appearance_description(image_path)

    if success:
        character.appearance = result
        db.session.commit()
        return jsonify({'success': True, 'appearance': result})
    else:
        return jsonify({'error': result}), 500

import io
import os
import uuid

from flask import Blueprint, current_app, jsonify, redirect, render_template, url_for
from flask_login import current_user, login_required
from PIL import Image, ImageOps

from forms import CharacterForm
from models import Character, SiteSettings, db
from services.access import ban_guard
from services.jobs import JobCancelled, job_runner
from services.log_service import log_activity
from services.vision_service import generate_appearance_description

character_bp = Blueprint('character', __name__, url_prefix='/character')

ALLOWED_IMAGE_FORMATS = {'JPEG', 'PNG', 'GIF', 'WEBP'}


class AvatarError(ValueError):
    """Понятная ошибка обработки аватарки — показывается пользователю."""


def save_avatar(file):
    """Проверяет и обрабатывает аватарку ДО записи на диск (аудит п. 30).

    - формат определяется Pillow по содержимому, а не по расширению;
    - размер ограничен MAX_AVATAR_SIZE;
    - EXIF-поворот применяется, анимация сводится к первому кадру;
    - файл появляется в uploads только после успешной обработки,
      запись атомарная (временный файл + replace).
    Возвращает имя файла или '' если файл не передан; бросает AvatarError.
    """
    if not file or not getattr(file, 'filename', ''):
        return ''

    raw = file.read()
    if not raw:
        return ''
    if len(raw) > current_app.config['MAX_AVATAR_SIZE']:
        raise AvatarError('Файл слишком большой: максимум 10 МБ.')

    try:
        img = Image.open(io.BytesIO(raw))
        img.load()  # полное декодирование, чтобы поймать битые файлы
    except Image.DecompressionBombError:
        raise AvatarError('Изображение слишком большое по разрешению.')
    except Exception:
        raise AvatarError('Не удалось прочитать изображение. Поддерживаются JPEG, PNG, GIF и WEBP.')

    source_format = (img.format or '').upper()
    if source_format not in ALLOWED_IMAGE_FORMATS:
        raise AvatarError('Поддерживаются только изображения JPEG, PNG, GIF и WEBP.')

    try:
        # Первый кадр анимации
        if getattr(img, 'is_animated', False):
            img.seek(0)
        # Учитываем EXIF-ориентацию
        img = ImageOps.exif_transpose(img)

        # Ресайзим с сохранением пропорций, потом кропим до квадрата
        size = 512
        width, height = img.size
        min_dim = min(width, height)
        left = (width - min_dim) // 2
        top = (height - min_dim) // 2
        img = img.crop((left, top, left + min_dim, top + min_dim))
        img = img.resize((size, size), Image.LANCZOS)

        if source_format == 'JPEG':
            out_format, ext = 'JPEG', '.jpg'
            img = img.convert('RGB')
            save_kwargs = {'quality': 90}
        elif source_format == 'WEBP':
            out_format, ext = 'WEBP', '.webp'
            img = img.convert('RGBA' if 'A' in img.getbands() else 'RGB')
            save_kwargs = {'quality': 90}
        else:
            # PNG и GIF (включая анимированные) сохраняем как PNG —
            # без палитр и проблем повторного сохранения GIF.
            out_format, ext = 'PNG', '.png'
            img = img.convert('RGBA' if 'A' in img.getbands() else 'RGB')
            save_kwargs = {}

        buf = io.BytesIO()
        img.save(buf, out_format, **save_kwargs)
    except AvatarError:
        raise
    except Exception as e:
        current_app.logger.warning(f'Ошибка обработки аватарки: {e}')
        raise AvatarError('Не удалось обработать изображение. Попробуйте другой файл.')

    filename = f"{uuid.uuid4().hex}{ext}"
    filepath = os.path.join(current_app.config['UPLOAD_FOLDER'], filename)
    tmp_path = filepath + '.tmp'
    try:
        with open(tmp_path, 'wb') as f:
            f.write(buf.getvalue())
        os.replace(tmp_path, filepath)
    except OSError as e:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        current_app.logger.error(f'Ошибка сохранения аватарки: {e}')
        raise AvatarError('Не удалось сохранить файл. Попробуйте ещё раз.')

    return filename


def delete_avatar(filename):
    """Удаляет файл аватарки."""
    if filename:
        filepath = os.path.join(current_app.config['UPLOAD_FOLDER'], filename)
        if os.path.exists(filepath):
            try:
                os.remove(filepath)
            except Exception as e:
                current_app.logger.warning(f"Ошибка удаления аватара: {e}")


@character_bp.route('/create', methods=['GET', 'POST'])
@login_required
def create():
    denied = ban_guard(json=False)
    if denied:
        return denied
    form = CharacterForm()
    settings = SiteSettings.get_settings()

    if form.validate_on_submit():
        try:
            avatar_filename = save_avatar(form.avatar.data) if form.avatar.data else ''
        except AvatarError as e:
            form.avatar.errors = list(form.avatar.errors) + [str(e)]
            return render_template('character/create.html', form=form, settings=settings, editing=False), 400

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
    denied = ban_guard(json=False)
    if denied:
        return denied
    character = Character.query.get_or_404(character_id)

    # Только создатель или админ может редактировать
    if character.creator_id != current_user.id and not current_user.is_admin:
        return redirect(url_for('main.index'))

    form = CharacterForm(obj=character)
    settings = SiteSettings.get_settings()

    if form.validate_on_submit():
        # Сначала обрабатываем новую аватарку, и только при успехе
        # заменяем старую — иначе ошибка загрузки теряла бы аватар.
        new_avatar = None
        if form.avatar.data:
            try:
                new_avatar = save_avatar(form.avatar.data)
            except AvatarError as e:
                form.avatar.errors = list(form.avatar.errors) + [str(e)]
                return render_template('character/create.html', form=form, character=character,
                                       settings=settings, editing=True), 400

        character.name = form.name.data.strip()
        character.first_message = form.first_message.data.strip() if form.first_message.data else ''
        character.behavior = form.behavior.data.strip() if form.behavior.data else ''
        character.appearance = form.appearance.data.strip() if form.appearance.data else ''
        character.is_private = form.is_private.data

        if new_avatar:
            delete_avatar(character.avatar_filename)
            character.avatar_filename = new_avatar

        db.session.commit()
        return redirect(url_for('main.index'))

    return render_template('character/create.html', form=form, character=character, settings=settings, editing=True)


@character_bp.route('/delete/<int:character_id>', methods=['POST'])
@login_required
def delete(character_id):
    denied = ban_guard()
    if denied:
        return denied
    character = Character.query.get_or_404(character_id)

    # Только создатель или админ может удалить
    if character.creator_id != current_user.id and not current_user.is_admin:
        return jsonify({'error': 'Нет прав'}), 403

    # Удаляем аватарку
    delete_avatar(character.avatar_filename)

    # Удаляем все чаты и сообщения этого персонажа
    from models import Message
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
    """Запускает фоновую генерацию внешности через Vision (аудит п. 50).

    Возвращает job_id сразу; результат и прогресс — через
    GET /character/appearance_job/<job_id>, отмена — POST .../cancel.
    """
    denied = ban_guard()
    if denied:
        return denied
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

    # Одна активная задача на персонажа: повторный клик не плодит потоки
    existing = job_runner.find_running('vision', current_user.id, character_id=character_id)
    if existing:
        return jsonify({'job_id': existing.id, 'status': existing.status}), 202

    app = current_app._get_current_object()
    user_id = current_user.id

    def run_vision(cancel_flag):
        with app.app_context():
            success, result = generate_appearance_description(image_path, cancel_flag=cancel_flag)
            if cancel_flag.is_set():
                raise JobCancelled()
            if not success:
                raise RuntimeError(result)
            char = db.session.get(Character, character_id)
            if char:
                char.appearance = result
                db.session.commit()
            return {'appearance': result}

    job = job_runner.start('vision', user_id, run_vision, meta={'character_id': character_id})
    return jsonify({'job_id': job.id, 'status': job.status}), 202


def _get_own_job_or_404(job_id):
    job = job_runner.get(job_id)
    if not job:
        return None, (jsonify({'error': 'Задача не найдена'}), 404)
    if job.user_id != current_user.id and not current_user.is_admin:
        return None, (jsonify({'error': 'Нет прав'}), 403)
    return job, None


@character_bp.route('/appearance_job/<job_id>')
@login_required
def appearance_job_status(job_id):
    job, error = _get_own_job_or_404(job_id)
    if error:
        return error
    return jsonify(job.snapshot())


@character_bp.route('/appearance_job/<job_id>/cancel', methods=['POST'])
@login_required
def appearance_job_cancel(job_id):
    job, error = _get_own_job_or_404(job_id)
    if error:
        return error
    job_runner.cancel(job.id)
    return jsonify({'success': True})

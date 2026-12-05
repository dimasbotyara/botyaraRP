import base64
import io
import os
import uuid
from urllib.parse import quote

from flask import (
    Blueprint,
    Response,
    abort,
    current_app,
    jsonify,
    redirect,
    render_template,
    request,
    send_from_directory,
    url_for,
)
from flask_login import current_user, login_required
from PIL import Image, ImageDraw, ImageOps
from PIL.PngImagePlugin import PngInfo

from forms import CharacterForm
from i18n import t
from models import Character, SiteSettings, db, invalidate_token_usage
from services.access import ban_guard, can_access_character
from services.avatar_storage import avatar_path
from services.character_card import (
    CardError,
    dump_character_card,
    parse_character_card,
    transliterate_ascii,
)
from services.chat_history import _create_chat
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
        raise AvatarError(t('error.avatar_too_big'))

    try:
        img = Image.open(io.BytesIO(raw))
        img.load()  # полное декодирование, чтобы поймать битые файлы
    except Image.DecompressionBombError:
        raise AvatarError(t('error.image_resolution'))
    except Exception:
        raise AvatarError(t('error.image_unreadable'))

    source_format = (img.format or '').upper()
    if source_format not in ALLOWED_IMAGE_FORMATS:
        raise AvatarError(t('error.image_format'))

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
        raise AvatarError(t('error.image_process'))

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
        raise AvatarError(t('error.image_save'))

    return filename


def delete_avatar(filename):
    """Удаляет файл аватарки, не выходя за пределы приватного хранилища."""
    filepath = avatar_path(current_app.config['UPLOAD_FOLDER'], filename)
    if filepath and os.path.isfile(filepath):
        try:
            os.remove(filepath)
        except OSError as e:
            current_app.logger.warning('Ошибка удаления аватара %s: %s', filename, e)


@character_bp.route('/avatar/<int:character_id>')
def avatar(character_id):
    """Отдаёт публичный аватар всем, а приватный — только владельцу/админу."""
    character = Character.query.get_or_404(character_id)
    if not character.avatar_filename:
        abort(404)

    if character.is_private and (
        not current_user.is_authenticated or not can_access_character(character, current_user)
    ):
        # Не раскрываем посторонним ни наличие приватного персонажа, ни файла.
        abort(404)

    filepath = avatar_path(current_app.config['UPLOAD_FOLDER'], character.avatar_filename)
    if not filepath or not os.path.isfile(filepath):
        abort(404)

    response = send_from_directory(
        current_app.config['UPLOAD_FOLDER'],
        os.path.basename(filepath),
        conditional=True,
    )
    response.headers['X-Content-Type-Options'] = 'nosniff'
    if character.is_private:
        response.headers['Cache-Control'] = 'private, no-store'
    else:
        # Перед каждым повторным показом кеш проверяет статус доступа:
        # персонажа могли перевести из публичного в приватный режим.
        response.headers['Cache-Control'] = 'public, max-age=0, must-revalidate'
    return response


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
        log_activity(t('log.character_created', name=character.name), level='action', category='character')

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

        # Имя/прямая речь/поведение/внешность входят в системный промпт:
        # после их изменения токены последней генерации устаревают (план, этап 5).
        old_prompt_fields = (character.name, character.first_message,
                             character.behavior, character.appearance)
        character.name = form.name.data.strip()
        character.first_message = form.first_message.data.strip() if form.first_message.data else ''
        character.behavior = form.behavior.data.strip() if form.behavior.data else ''
        character.appearance = form.appearance.data.strip() if form.appearance.data else ''
        character.is_private = form.is_private.data

        if (character.name, character.first_message,
                character.behavior, character.appearance) != old_prompt_fields:
            invalidate_token_usage(character_id=character.id)

        if new_avatar:
            delete_avatar(character.avatar_filename)
            character.avatar_filename = new_avatar

        db.session.commit()
        return redirect(url_for('main.index'))

    return render_template('character/create.html', form=form, character=character, settings=settings, editing=True)


def _attachment_header(name, suffix):
    """Content-Disposition с безопасным именем файла.

    HTTP-заголовки кодируются в latin-1, а имена персонажей бывают
    кириллицей: ASCII-вариант идёт в filename, настоящее имя — в
    RFC 5987 filename* (UTF-8 percent-encoded).
    """
    name = (name or '').strip() or 'character'
    ascii_name = (transliterate_ascii(name) or 'character')[:80] + suffix
    utf8_name = quote(name[:80] + suffix, safe='')
    return ("attachment; filename=" + ascii_name
            + "; filename*=UTF-8''" + utf8_name)


@character_bp.route('/export/<int:character_id>')
@login_required
def export_card(character_id):
    """Скачать карточку персонажа (Tavern V2 JSON, план этап 5).

    Создатель или админ получают полную карточку; остальные — публичную
    (приватный персонаж не экспортируется чужим людям).
    """
    character = Character.query.get_or_404(character_id)
    is_owner = character.creator_id == current_user.id or current_user.is_admin
    if character.is_private and not is_owner:
        return jsonify({'error': t('error.no_access_to_character')}), 403

    payload = dump_character_card(character)
    log_activity(t('log.card_exported', name=character.name), level='action', category='character')
    return Response(
        payload,
        mimetype='application/json',
        headers={'Content-Disposition': _attachment_header(character.name, '.card.json')},
    )


@character_bp.route('/import', methods=['GET', 'POST'])
@login_required
def import_card():
    """Импорт карточки персонажа из JSON (Tavern V2) или PNG-метаданных."""
    denied = ban_guard(json=False)
    if denied:
        return denied

    if request.method == 'GET':
        return render_template('character/import.html')

    upload = request.files.get('card')
    if not upload or not upload.filename:
        return jsonify({'error': t('error.no_file')}), 400

    try:
        fields = parse_character_card(upload.read(), upload.filename)
    except CardError as e:
        return jsonify({'error': str(e)}), 400

    character = Character(creator_id=current_user.id, **fields)
    db.session.add(character)
    db.session.commit()
    log_activity(t('log.card_imported', name=character.name), level='action', category='character')

    # Сразу начинаем чат: пользователь попадает в него и видит приветствие
    # с уже подставленными {{char}}/{{user}}, а не пустое состояние.
    redirect_url = url_for('chat.character_chats', character_id=character.id)
    chat = None
    if character.first_message:
        chat = _create_chat(character)
        redirect_url = url_for('chat.character_chats', character_id=character.id, chat_id=chat.id)
    return jsonify({
        'success': True,
        'character_id': character.id,
        'chat_id': chat.id if chat else None,
        'redirect': redirect_url,
    })


@character_bp.route('/export/<int:character_id>/tavern.png')
@login_required
def export_card_png(character_id):
    """Tavern PNG-карточка: аватарка + JSON в tEXt-чанке ``chara``.

    Если у персонажа нет аватарки, генерируется простой плейсхолдер,
    чтобы карточка оставалась корректным PNG.
    """
    character = Character.query.get_or_404(character_id)
    is_owner = character.creator_id == current_user.id or current_user.is_admin
    if character.is_private and not is_owner:
        return jsonify({'error': t('error.no_access_to_character')}), 403

    image = None
    if character.avatar_filename:
        path = avatar_path(current_app.config['UPLOAD_FOLDER'], character.avatar_filename)
        if path and os.path.isfile(path):
            try:
                image = Image.open(path)
                image.load()
            except Exception:
                image = None
    if image is None:
        image = Image.new('RGB', (256, 256), (30, 30, 46))
        draw = ImageDraw.Draw(image)
        letter = (character.name or '?')[:1].upper()
        draw.text((110, 110), letter, fill=(203, 166, 247))
    else:
        image = image.convert('RGB')

    # dump_character_card уже отдаёт JSON-строку — в tEXt её и кладём.
    metadata = base64.b64encode(dump_character_card(character).encode('utf-8')).decode('ascii')
    info = PngInfo()
    info.add_text('chara', metadata)
    buf = io.BytesIO()
    image.save(buf, 'PNG', pnginfo=info)
    return Response(buf.getvalue(), mimetype='image/png', headers={
        'Content-Disposition': _attachment_header(character.name, '.png'),
    })


@character_bp.route('/delete/<int:character_id>', methods=['POST'])
@login_required
def delete(character_id):
    denied = ban_guard()
    if denied:
        return denied
    character = Character.query.get_or_404(character_id)

    # Только создатель или админ может удалить
    if character.creator_id != current_user.id and not current_user.is_admin:
        return jsonify({'error': t('error.forbidden')}), 403

    # Удаляем аватарку
    delete_avatar(character.avatar_filename)

    # Удаляем все чаты и сообщения этого персонажа
    from models import Message
    for chat in character.chats:
        Message.query.filter_by(chat_id=chat.id).delete()
        db.session.delete(chat)

    db.session.delete(character)
    db.session.commit()
    log_activity(t('log.character_deleted', name=character.name), level='action', category='character')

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
        return jsonify({'error': t('error.forbidden')}), 403

    if not character.avatar_filename:
        return jsonify({'error': t('error.avatar_required')}), 400

    settings = SiteSettings.get_settings()
    if not settings.vision_enabled or not settings.vision_model:
        return jsonify({'error': t('error.vision_not_configured')}), 400

    image_path = avatar_path(current_app.config['UPLOAD_FOLDER'], character.avatar_filename)
    if not image_path or not os.path.isfile(image_path):
        return jsonify({'error': t('error.avatar_not_found')}), 404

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
                # Внешность входит в системный промпт — маркеры
                # точных токенов чатов этого персонажа устарели.
                invalidate_token_usage(character_id=character_id)
                db.session.commit()
            return {'appearance': result}

    job = job_runner.start('vision', user_id, run_vision, meta={'character_id': character_id})
    return jsonify({'job_id': job.id, 'status': job.status}), 202


def _get_own_job_or_404(job_id):
    job = job_runner.get(job_id)
    if not job:
        return None, (jsonify({'error': t('error.job_not_found')}), 404)
    if job.user_id != current_user.id and not current_user.is_admin:
        return None, (jsonify({'error': t('error.forbidden')}), 403)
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

import os
import shutil
import tempfile
from datetime import timedelta
from functools import wraps

from flask import Blueprint, current_app, flash, jsonify, redirect, render_template, request, send_file, url_for
from flask_login import current_user, login_required

from forms import AdminSettingsForm
from i18n import t
from models import (
    Ban,
    Character,
    Chat,
    Message,
    SiteSettings,
    User,
    character_stats_map,
    db,
    invalidate_token_usage,
)
from services.backup_service import create_backup, restore_backup
from services.llm_service import get_available_models
from services.log_service import log_activity
from services.request_params import int_arg, json_object, text_field
from services.search import escape_like
from services.timeutils import utcnow

admin_bp = Blueprint('admin', __name__, url_prefix='/admin')

# Верхняя граница лимита токенов — как в UserTokenLimitForm (forms.py).
MAX_TOKEN_LIMIT = 10000000

# Длительности банов: значение формы -> timedelta (None — навсегда).
_BAN_DURATIONS = {
    '10s': timedelta(seconds=10),
    '1m': timedelta(minutes=1),
    '5m': timedelta(minutes=5),
    '30m': timedelta(minutes=30),
    '1h': timedelta(hours=1),
    '6h': timedelta(hours=6),
    '12h': timedelta(hours=12),
    '1d': timedelta(days=1),
    '3d': timedelta(days=3),
    '7d': timedelta(days=7),
    '30d': timedelta(days=30),
    'permanent': None,
}


def admin_required(f):
    @wraps(f)
    @login_required
    def decorated(*args, **kwargs):
        if not current_user.is_admin:
            return redirect(url_for('main.index'))
        return f(*args, **kwargs)
    return decorated


@admin_bp.route('/')
@admin_required
def index():
    """Главная страница админ-панели."""
    settings = SiteSettings.get_settings()
    users = User.query.order_by(User.created_at.desc()).all()
    characters = Character.query.order_by(Character.created_at.desc()).all()
    active_bans = Ban.query.all()

    # Фильтруем активные баны
    active_bans = [b for b in active_bans if b.is_active()]

    stats = {
        'total_users': User.query.count(),
        'total_characters': Character.query.count(),
        'total_chats': Chat.query.count(),
        'total_messages': Message.query.count(),
        'active_bans': len(active_bans),
    }

    # Агрегаты персонажей одним набором запросов (аудит п. 45)
    char_stats = character_stats_map(c.id for c in characters)

    return render_template('admin/index.html',
                           settings=settings,
                           users=users,
                           characters=characters,
                           char_stats=char_stats,
                           active_bans=active_bans,
                           stats=stats)


@admin_bp.route('/settings', methods=['GET', 'POST'])
@admin_required
def settings():
    """Настройки сайта."""
    site_settings = SiteSettings.get_settings()

    # Получаем список моделей. Сохранённые значения остаются в choices,
    # даже если LM Studio недоступна (аудит п. 29) — иначе валидация
    # мешала бы редактировать остальные настройки.
    requested_host = request.form.get('lm_studio_host') if request.method == 'POST' else None
    requested_port = request.form.get('lm_studio_port') if request.method == 'POST' else None
    try:
        requested_port = int(requested_port) if requested_port else None
    except (TypeError, ValueError):
        requested_port = None
    models = get_available_models(host=requested_host, port=requested_port)

    def build_choices(saved_value):
        choices = [('', t('admin.settings.not_selected'))] + [(m, m) for m in models]
        if saved_value and saved_value not in models:
            choices.append((saved_value, t('admin.settings.unavailable', model=saved_value)))
        return choices

    form = AdminSettingsForm(obj=site_settings)
    form.rp_model.choices = build_choices(site_settings.rp_model)
    form.vision_model.choices = build_choices(site_settings.vision_model)

    if form.validate_on_submit():
        # Глобальный промпт и модель меняют системную часть/токенизацию
        # запроса — сохранённые токены последней генерации устаревают
        # во всех чатах (план, этап 5).
        old_prompt_signature = (site_settings.global_system_prompt, site_settings.rp_model)
        site_settings.site_name = form.site_name.data.strip()
        site_settings.lm_studio_host = form.lm_studio_host.data.strip()
        site_settings.lm_studio_port = form.lm_studio_port.data
        site_settings.rp_model = form.rp_model.data
        site_settings.vision_model = form.vision_model.data
        site_settings.vision_enabled = form.vision_enabled.data
        site_settings.global_system_prompt = form.global_system_prompt.data.strip() if form.global_system_prompt.data else ''
        if form.default_token_limit.data is not None:
            site_settings.default_token_limit = form.default_token_limit.data
        site_settings.context_size = form.context_size.data
        site_settings.max_response_tokens = form.max_response_tokens.data
        # Пустое поле (старая вкладка, неполный POST) не затирает значение.
        if form.temperature.data is not None:
            site_settings.temperature = float(form.temperature.data)
        if form.top_p.data is not None:
            site_settings.top_p = float(form.top_p.data)

        if (site_settings.global_system_prompt, site_settings.rp_model) != old_prompt_signature:
            invalidate_token_usage(everywhere=True)
        db.session.commit()
        SiteSettings.invalidate_cache()
        flash(t('flash.settings_saved'), 'success')
        return redirect(url_for('admin.settings'))

    return render_template('admin/settings.html', form=form, settings=site_settings)


@admin_bp.route('/refresh_models')
@admin_required
def refresh_models():
    """AJAX: получить модели с адреса LM Studio из формы (включая несохранённый)."""
    host = (request.args.get('host') or '').strip() or None
    raw_port = request.args.get('port')
    try:
        port = int(raw_port) if raw_port else None
        if port is not None and not 1 <= port <= 65535:
            raise ValueError
    except (TypeError, ValueError):
        return jsonify({'error': 'invalid_port'}), 400
    models = get_available_models(host=host, port=port)
    return jsonify(models)


@admin_bp.route('/users')
@admin_required
def users():
    """Список пользователей."""
    users = User.query.order_by(User.created_at.desc()).all()
    return render_template('admin/users.html', users=users)


@admin_bp.route('/user/<int:user_id>/token_limit', methods=['POST'])
@admin_required
def set_user_token_limit(user_id):
    """Установить лимит токенов для конкретного пользователя."""
    user = User.query.get_or_404(user_id)
    data = json_object()
    new_limit = data.get('token_limit', 32000)

    try:
        new_limit = int(new_limit)
        if new_limit < 0:
            new_limit = 0
    except (ValueError, TypeError, OverflowError):
        return jsonify({'error': t('error.invalid_value')}), 400

    # Верхняя граница как в форме админки (UserTokenLimitForm):
    # без неё значение больше 2**63-1 роняло commit в OverflowError (500).
    if new_limit > MAX_TOKEN_LIMIT:
        return jsonify({'error': t('error.invalid_value')}), 400

    user.token_limit_per_hour = new_limit
    db.session.commit()

    return jsonify({'success': True, 'new_limit': new_limit})


@admin_bp.route('/user/<int:user_id>/admin', methods=['POST'])
@admin_required
def set_user_admin(user_id):
    """Выдать/снять права администратора (обновляет и БД, и admins.txt)."""
    from services.admin_service import set_admin

    user = User.query.get_or_404(user_id)
    data = json_object()
    make_admin = bool(data.get('is_admin'))

    # Свои права менять нельзя — защита от случайного самопонижения
    # и от потери последнего админа (аналогично бану самого себя).
    if user.id == current_user.id:
        return jsonify({'error': t('flash.cannot_change_own_admin')}), 400

    try:
        set_admin(user, make_admin)
    except OSError:
        return jsonify({'error': t('flash.admins_file_error')}), 500

    log_activity(
        f'{"Выданы" if make_admin else "Сняты"} права администратора: {user.username} (через админку)',
        level='action', category='admin')
    return jsonify({'success': True, 'is_admin': user.is_admin})


@admin_bp.route('/ban', methods=['POST'])
@admin_required
def ban_user():
    """Забанить пользователя."""
    # JSON-тело может быть не словарём (список/строка/число) — тогда
    # читаем форму, а не падаем на data.get(...) с 500.
    data = request.get_json(silent=True) if request.is_json else None
    if isinstance(data, dict):
        username = text_field(data, 'username').strip()
        ip_address = text_field(data, 'ip_address').strip()
        reason = text_field(data, 'reason').strip()
        duration = text_field(data, 'duration', '1h')
    else:
        username = request.form.get('username', '').strip()
        ip_address = request.form.get('ip_address', '').strip()
        reason = request.form.get('reason', '').strip()
        duration = request.form.get('duration', '1h')

    if not isinstance(duration, str) or duration not in _BAN_DURATIONS:
        duration = '1h'

    if not username and not ip_address:
        if request.is_json:
            return jsonify({'error': t('flash.ban_need_target')}), 400
        flash(t('flash.ban_need_target'), 'error')
        return redirect(url_for('admin.index'))

    is_permanent = (duration == 'permanent')
    expires_at = None
    if not is_permanent:
        delta = _BAN_DURATIONS.get(duration, timedelta(hours=1))
        expires_at = utcnow() + delta

    # Находим пользователя если указан ник
    user_id = None
    banned_ip = ip_address
    if username:
        user = User.query.filter_by(username=username.lower()).first()
        if user:
            user_id = user.id
            if not banned_ip:
                banned_ip = user.last_ip
        else:
            if request.is_json:
                return jsonify({'error': t('flash.user_not_found')}), 404
            flash(t('flash.user_not_found'), 'error')
            return redirect(url_for('admin.index'))

    # Не даём банить самого себя
    if user_id == current_user.id:
        if request.is_json:
            return jsonify({'error': t('flash.cannot_ban_self')}), 400
        flash(t('flash.cannot_ban_self'), 'error')
        return redirect(url_for('admin.index'))

    ban = Ban(
        user_id=user_id,
        banned_ip=banned_ip or '',
        reason=reason,
        is_permanent=is_permanent,
        expires_at=expires_at,
        banned_by=current_user.id
    )
    db.session.add(ban)
    db.session.commit()
    log_activity(f'Забанен: {username or ip_address}, причина: {reason}, длительность: {duration}', level='action', category='admin')

    if request.is_json:
        return jsonify({'success': True})

    flash(t('flash.user_banned'), 'success')
    return redirect(url_for('admin.index'))


@admin_bp.route('/unban/<int:ban_id>', methods=['POST'])
@admin_required
def unban(ban_id):
    """Разбанить."""
    ban = Ban.query.get_or_404(ban_id)
    db.session.delete(ban)
    db.session.commit()
    log_activity(f'Разбанен: ban_id={ban_id}', level='action', category='admin')

    if request.is_json:
        return jsonify({'success': True})

    flash(t('flash.ban_lifted'), 'success')
    return redirect(url_for('admin.index'))


@admin_bp.route('/delete_character/<int:character_id>', methods=['POST'])
@admin_required
def admin_delete_character(character_id):
    """Админ удаляет персонажа."""
    character = Character.query.get_or_404(character_id)

    # Удаляем аватарку
    from routes.character import delete_avatar
    delete_avatar(character.avatar_filename)

    # Удаляем чаты и сообщения
    for chat in character.chats:
        Message.query.filter_by(chat_id=chat.id).delete()
        db.session.delete(chat)

    db.session.delete(character)
    db.session.commit()
    log_activity(f'Админ удалил персонажа: {character.name}', level='action', category='admin')

    if request.is_json:
        return jsonify({'success': True})

    flash(t('flash.character_deleted'), 'success')
    return redirect(url_for('admin.index'))

@admin_bp.route('/logs')
@admin_required
def logs():
    """Страница логов с пагинацией, поиском и фильтрами (аудит п. 48)."""
    from models import ActivityLog

    page = int_arg('page', 1, minimum=1)
    category = request.args.get('category', '')
    level = request.args.get('level', '')
    search = request.args.get('q', '').strip()

    query = ActivityLog.query

    if category:
        query = query.filter_by(category=category)
    if level:
        query = query.filter_by(level=level)
    if search:
        query = query.filter(ActivityLog.message.ilike(f'%{escape_like(search)}%', escape='\\'))

    pagination = query.order_by(ActivityLog.created_at.desc()).paginate(
        page=page, per_page=50, error_out=False)

    categories = ['auth', 'chat', 'character', 'admin', 'system']
    levels = ['info', 'warn', 'error', 'action']

    return render_template('admin/logs.html',
                           logs=pagination.items,
                           pagination=pagination,
                           categories=categories,
                           levels=levels,
                           current_category=category,
                           current_level=level,
                           current_search=search)


@admin_bp.route('/logs/clear', methods=['POST'])
@admin_required
def clear_logs():
    """Очистить логи."""
    from models import ActivityLog
    ActivityLog.query.delete()
    db.session.commit()
    log_activity('Логи очищены', level='action', category='admin')
    return jsonify({'success': True})


@admin_bp.route('/backup')
@admin_required
def backup():
    """Страница бэкапов."""
    return render_template('admin/backup.html')


@admin_bp.route('/backup/create', methods=['POST'])
@admin_required
def create_backup_route():
    """Создать и скачать бэкап."""
    try:
        upload_folder = current_app.config['UPLOAD_FOLDER']
        db_path = current_app.config['SQLALCHEMY_DATABASE_URI'].replace('sqlite:///', '')

        backup_path = create_backup(upload_folder, db_path)

        log_activity('Создан бэкап', level='action', category='admin')

        response = send_file(
            backup_path,
            as_attachment=True,
            download_name=os.path.basename(backup_path),
            mimetype='application/zip'
        )
        # Временная папка бэкапа удаляется после отправки файла,
        # а не остаётся в /tmp навсегда (аудит п. 33).
        backup_dir = os.path.dirname(backup_path)
        response.call_on_close(lambda: shutil.rmtree(backup_dir, ignore_errors=True))
        return response
    except Exception as e:
        if request.is_json:
            return jsonify({'error': str(e)}), 500
        flash(t('flash.backup_create_error', error=e), 'error')
        return redirect(url_for('admin.backup'))


@admin_bp.route('/backup/restore', methods=['POST'])
@admin_required
def restore_backup_route():
    """Восстановить из бэкапа."""
    if 'backup_file' not in request.files:
        return jsonify({'error': t('error.no_file')}), 400

    file = request.files['backup_file']
    if not file.filename or not file.filename.endswith('.zip'):
        return jsonify({'error': t('error.zip_required')}), 400

    # Сохраняем во временный файл
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix='.zip')
    try:
        file.save(tmp.name)
        tmp.close()

        upload_folder = current_app.config['UPLOAD_FOLDER']
        success, message, stats = restore_backup(tmp.name, upload_folder)

        if success:
            SiteSettings.invalidate_cache()
            # admins.txt остаётся источником прав: применяем его поверх
            # восстановленной базы, чтобы права не «переехали» из бэкапа.
            from services.admin_service import sync_from_file
            sync_from_file(force=True)
            log_activity(f'Бэкап восстановлен: {stats}', level='action', category='admin')

        return jsonify({
            'success': success,
            'message': message,
            'stats': stats
        })

    except Exception as e:
        return jsonify({'error': str(e)}), 500
    finally:
        try:
            os.unlink(tmp.name)
        except OSError:
            pass

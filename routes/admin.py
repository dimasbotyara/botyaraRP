from flask import Blueprint, render_template, redirect, url_for, request, jsonify, flash
from flask_login import login_required, current_user
from models import db, User, Ban, SiteSettings, Character, Chat, Message
from forms import AdminSettingsForm, BanForm, UserTokenLimitForm
from services.llm_service import get_available_models
from datetime import datetime, timedelta
from functools import wraps
from services.log_service import log_activity
import os
import tempfile
from flask import send_file, current_app
from services.backup_service import create_backup, restore_backup

admin_bp = Blueprint('admin', __name__, url_prefix='/admin')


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
    now = datetime.utcnow()
    active_bans = [b for b in active_bans if b.is_active()]

    stats = {
        'total_users': User.query.count(),
        'total_characters': Character.query.count(),
        'total_chats': Chat.query.count(),
        'total_messages': Message.query.count(),
        'active_bans': len(active_bans),
    }

    return render_template('admin/index.html',
                           settings=settings,
                           users=users,
                           characters=characters,
                           active_bans=active_bans,
                           stats=stats)


@admin_bp.route('/settings', methods=['GET', 'POST'])
@admin_required
def settings():
    """Настройки сайта."""
    site_settings = SiteSettings.get_settings()

    # Получаем список моделей
    models = get_available_models()
    model_choices = [('', '-- Не выбрана --')] + [(m, m) for m in models]

    form = AdminSettingsForm(obj=site_settings)
    form.rp_model.choices = model_choices
    form.vision_model.choices = model_choices

    if form.validate_on_submit():
        site_settings.site_name = form.site_name.data.strip()
        site_settings.lm_studio_host = form.lm_studio_host.data.strip()
        site_settings.lm_studio_port = form.lm_studio_port.data
        site_settings.rp_model = form.rp_model.data
        site_settings.vision_model = form.vision_model.data
        site_settings.vision_enabled = form.vision_enabled.data
        site_settings.global_system_prompt = form.global_system_prompt.data.strip() if form.global_system_prompt.data else ''
        site_settings.default_token_limit = form.default_token_limit.data

        db.session.commit()
        flash('Настройки сохранены', 'success')
        return redirect(url_for('admin.settings'))

    return render_template('admin/settings.html', form=form, settings=site_settings)


@admin_bp.route('/refresh_models')
@admin_required
def refresh_models():
    """AJAX: обновить список моделей."""
    models = get_available_models()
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
    data = request.get_json()
    new_limit = data.get('token_limit', 32000)

    try:
        new_limit = int(new_limit)
        if new_limit < 0:
            new_limit = 0
    except (ValueError, TypeError):
        return jsonify({'error': 'Неверное значение'}), 400

    user.token_limit_per_hour = new_limit
    db.session.commit()

    return jsonify({'success': True, 'new_limit': new_limit})


@admin_bp.route('/ban', methods=['POST'])
@admin_required
def ban_user():
    """Забанить пользователя."""
    data = request.get_json() if request.is_json else None

    if data:
        username = data.get('username', '').strip()
        ip_address = data.get('ip_address', '').strip()
        reason = data.get('reason', '').strip()
        duration = data.get('duration', '1h')
    else:
        username = request.form.get('username', '').strip()
        ip_address = request.form.get('ip_address', '').strip()
        reason = request.form.get('reason', '').strip()
        duration = request.form.get('duration', '1h')

    if not username and not ip_address:
        if request.is_json:
            return jsonify({'error': 'Укажите имя пользователя или IP'}), 400
        flash('Укажите имя пользователя или IP', 'error')
        return redirect(url_for('admin.index'))

    # Парсим длительность
    duration_map = {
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

    is_permanent = (duration == 'permanent')
    expires_at = None
    if not is_permanent:
        delta = duration_map.get(duration, timedelta(hours=1))
        expires_at = datetime.utcnow() + delta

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
                return jsonify({'error': 'Пользователь не найден'}), 404
            flash('Пользователь не найден', 'error')
            return redirect(url_for('admin.index'))

    # Не даём банить самого себя
    if user_id == current_user.id:
        if request.is_json:
            return jsonify({'error': 'Нельзя забанить самого себя'}), 400
        flash('Нельзя забанить самого себя', 'error')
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

    flash(f'Пользователь забанен', 'success')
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

    flash('Бан снят', 'success')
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

    flash('Персонаж удалён', 'success')
    return redirect(url_for('admin.index'))

@admin_bp.route('/logs')
@admin_required
def logs():
    """Страница логов."""
    from models import ActivityLog

    page = request.args.get('page', 1, type=int)
    category = request.args.get('category', '')
    level = request.args.get('level', '')

    query = ActivityLog.query

    if category:
        query = query.filter_by(category=category)
    if level:
        query = query.filter_by(level=level)

    logs = query.order_by(ActivityLog.created_at.desc()).limit(200).all()

    categories = ['auth', 'chat', 'character', 'admin', 'system']
    levels = ['info', 'warn', 'error', 'action']

    return render_template('admin/logs.html',
                           logs=logs,
                           categories=categories,
                           levels=levels,
                           current_category=category,
                           current_level=level)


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

        return send_file(
            backup_path,
            as_attachment=True,
            download_name=os.path.basename(backup_path),
            mimetype='application/zip'
        )
    except Exception as e:
        if request.is_json:
            return jsonify({'error': str(e)}), 500
        flash(f'Ошибка создания бэкапа: {str(e)}', 'error')
        return redirect(url_for('admin.backup'))


@admin_bp.route('/backup/restore', methods=['POST'])
@admin_required
def restore_backup_route():
    """Восстановить из бэкапа."""
    if 'backup_file' not in request.files:
        return jsonify({'error': 'Файл не выбран'}), 400

    file = request.files['backup_file']
    if not file.filename or not file.filename.endswith('.zip'):
        return jsonify({'error': 'Нужен ZIP-файл'}), 400

    # Сохраняем во временный файл
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix='.zip')
    try:
        file.save(tmp.name)
        tmp.close()

        upload_folder = current_app.config['UPLOAD_FOLDER']
        success, message, stats = restore_backup(tmp.name, upload_folder)

        if success:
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

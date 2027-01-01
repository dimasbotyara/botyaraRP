from flask import Blueprint, current_app, jsonify, request, send_file, url_for
from flask_login import current_user, login_required, logout_user

from i18n import t
from models import ActivityLog, User, db
from services.access import ban_guard
from services.account_service import (
    AccountDeletionError,
    build_account_export,
    cleanup_export,
    delete_account,
)
from services.jobs import job_runner
from services.queue_service import generation_queue
from services.rate_limit import login_limiter
from services.request_params import payload_object, text_field

account_bp = Blueprint('account', __name__, url_prefix='/account')


def _delete_rate_key(user_id):
    return f'account-delete|{user_id}'


@account_bp.route('/export')
@login_required
def export():
    """Скачивание ZIP со своими данными (JSON + собственные аватары)."""
    denied = ban_guard(json=False)
    if denied:
        return denied
    user = db.session.get(User, current_user.id)
    zip_path = build_account_export(user, current_app.config['UPLOAD_FOLDER'])
    response = send_file(
        zip_path,
        as_attachment=True,
        download_name=zip_path.rsplit('/', 1)[-1],
        mimetype='application/zip',
    )
    # Временная папка удаляется после отправки, как и у бэкапов админа.
    response.call_on_close(lambda: cleanup_export(zip_path))
    response.headers['Cache-Control'] = 'no-store'
    return response


@account_bp.route('/delete', methods=['POST'])
@login_required
def delete():
    """Необратимое удаление аккаунта: пароль и ввод логина как подтверждение."""
    denied = ban_guard()
    if denied:
        return denied

    data = payload_object()
    # Не-строки (число в JSON, например confirm_username: 5) раньше
    # роняли .strip()/check_password() в 500 — приводим к строке.
    password = text_field(data, 'password')
    confirm_username = text_field(data, 'confirm_username').strip().lower()

    user = db.session.get(User, current_user.id)
    if user is None:
        return jsonify({'error': t('error.forbidden')}), 403
    if user.is_admin:
        return jsonify({'error': t('error.account_delete_admin')}), 403

    key = _delete_rate_key(user.id)
    limit = current_app.config['LOGIN_ATTEMPT_LIMIT']
    window = current_app.config['LOGIN_ATTEMPT_WINDOW']
    if login_limiter.is_limited(key, limit, window):
        retry = login_limiter.retry_after(key, window)
        return jsonify({'error': t('error.account_delete_rate_limited', retry=retry)}), 429, {
            'Retry-After': str(retry)}

    if confirm_username != user.username:
        return jsonify({'error': t('error.account_delete_confirm_mismatch')}), 400
    if not user.check_password(password):
        login_limiter.hit(key, window)
        return jsonify({'error': t('error.account_delete_wrong_password')}), 403

    login_limiter.reset(key)
    generation_queue.cancel_by_prefix(f'{user.id}_')
    job_runner.cancel_user_jobs(user.id)

    try:
        delete_account(user, current_app.config['UPLOAD_FOLDER'])
    except AccountDeletionError as e:
        return jsonify({'error': t(e.key)}), 403

    logout_user()
    # Журнал пишем без user_id: пользователя уже нет.
    ActivityLog.log(t('log.account_deleted'), level='action', category='auth',
                    user_id=None, ip_address=request.remote_addr or '')
    return jsonify({'success': True, 'redirect': url_for('auth.login')})

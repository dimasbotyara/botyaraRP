from models import ActivityLog, db
from flask_login import current_user
from flask import request


def log_activity(message, level='info', category='system'):
    """Удобная обёртка для логирования."""
    user_id = None
    ip = ''

    try:
        if current_user and current_user.is_authenticated:
            user_id = current_user.id
        ip = request.remote_addr or ''
    except RuntimeError:
        pass

    ActivityLog.log(
        message=message,
        level=level,
        category=category,
        user_id=user_id,
        ip_address=ip
    )

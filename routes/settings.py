from flask import Blueprint, jsonify, render_template, request
from flask_login import current_user, login_required

from models import db

settings_bp = Blueprint('settings', __name__, url_prefix='/settings')

CATPPUCCIN_ACCENT_COLORS = [
    {'id': 'rosewater', 'name': 'Розовая вода'},
    {'id': 'flamingo', 'name': 'Фламинго'},
    {'id': 'pink', 'name': 'Розовый'},
    {'id': 'mauve', 'name': 'Лиловый'},
    {'id': 'red', 'name': 'Красный'},
    {'id': 'maroon', 'name': 'Бордовый'},
    {'id': 'peach', 'name': 'Персиковый'},
    {'id': 'yellow', 'name': 'Жёлтый'},
    {'id': 'green', 'name': 'Зелёный'},
    {'id': 'teal', 'name': 'Бирюзовый'},
    {'id': 'sky', 'name': 'Небесный'},
    {'id': 'sapphire', 'name': 'Сапфировый'},
    {'id': 'blue', 'name': 'Синий'},
    {'id': 'lavender', 'name': 'Лавандовый'},
]

ALLOWED_COLOR_IDS = [c['id'] for c in CATPPUCCIN_ACCENT_COLORS]


@settings_bp.route('/')
@login_required
def index():
    """Страница настроек пользователя."""
    return render_template('settings/index.html', accent_colors=CATPPUCCIN_ACCENT_COLORS)


@settings_bp.route('/update', methods=['POST'])
@login_required
def update():
    """AJAX автосохранение настроек."""
    data = request.get_json(silent=True) or {}

    field = data.get('field')
    value = data.get('value')

    allowed_fields = {
        'display_name': lambda v: setattr(current_user, 'display_name', str(v).strip()[:80]),
        'show_name_to_ai': lambda v: setattr(current_user, 'show_name_to_ai', bool(v)),
        'personalization': lambda v: setattr(current_user, 'personalization', str(v).strip()[:5000]),
        'accent_color': lambda v: setattr(current_user, 'accent_color', str(v)) if str(v) in ALLOWED_COLOR_IDS else None,
        'theme': lambda v: setattr(current_user, 'theme', str(v)) if str(v) in ('dark', 'light') else None,
    }

    if field in allowed_fields:
        allowed_fields[field](value)
        db.session.commit()
        return jsonify({'success': True})

    return jsonify({'error': 'Неизвестное поле'}), 400

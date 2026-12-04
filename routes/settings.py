from flask import Blueprint, g, jsonify, redirect, request, url_for
from flask_login import current_user, login_required

from i18n import LANGUAGE_CHOICES, normalize_language, t
from models import db

settings_bp = Blueprint('settings', __name__, url_prefix='/settings')

# Идентификаторы акцентных цветов; подписи переводятся по ключам
# color.<id> в момент рендера (i18n).
CATPPUCCIN_ACCENT_COLORS = [
    {'id': 'rosewater', 'key': 'color.rosewater'},
    {'id': 'flamingo', 'key': 'color.flamingo'},
    {'id': 'pink', 'key': 'color.pink'},
    {'id': 'mauve', 'key': 'color.mauve'},
    {'id': 'red', 'key': 'color.red'},
    {'id': 'maroon', 'key': 'color.maroon'},
    {'id': 'peach', 'key': 'color.peach'},
    {'id': 'yellow', 'key': 'color.yellow'},
    {'id': 'green', 'key': 'color.green'},
    {'id': 'teal', 'key': 'color.teal'},
    {'id': 'sky', 'key': 'color.sky'},
    {'id': 'sapphire', 'key': 'color.sapphire'},
    {'id': 'blue', 'key': 'color.blue'},
    {'id': 'lavender', 'key': 'color.lavender'},
]

ALLOWED_COLOR_IDS = [c['id'] for c in CATPPUCCIN_ACCENT_COLORS]
ALLOWED_LANGUAGES = [c['code'] for c in LANGUAGE_CHOICES]


def _apply_language(value):
    """Сохраняет язык аккаунта; неизвестное значение игнорируется."""
    code = normalize_language(value)
    if code and code in ALLOWED_LANGUAGES:
        current_user.language = code
        return code
    return None


@settings_bp.route('/')
@login_required
def index():
    """Настройки — оверлей, а не отдельное окно (см. base.html).

    Прямой переход на /settings/ ведёт на главную с открытой панелью:
    под размытым фоном остаётся реальный экран приложения, а не пустая
    страница.
    """
    return redirect(url_for('main.index', panel='settings'))


@settings_bp.route('/update', methods=['POST'])
@login_required
def update():
    """AJAX автосохранение настроек. Язык дополнительно фиксируется в cookie."""
    data = request.get_json(silent=True) or {}

    field = data.get('field')
    value = data.get('value')

    allowed_fields = {
        'display_name': lambda v: setattr(current_user, 'display_name', str(v).strip()[:80]),
        'show_name_to_ai': lambda v: setattr(current_user, 'show_name_to_ai', bool(v)),
        'personalization': lambda v: setattr(current_user, 'personalization', str(v).strip()[:5000]),
        'accent_color': lambda v: setattr(current_user, 'accent_color', str(v)) if str(v) in ALLOWED_COLOR_IDS else None,
        'theme': lambda v: setattr(current_user, 'theme', str(v)) if str(v) in ('dark', 'light') else None,
        'language': _apply_language,
    }

    if field in allowed_fields:
        result = allowed_fields[field](value)
        db.session.commit()
        if field == 'language' and result:
            # Cookie выставит after_request (app.persist_language_cookie).
            g.language_selected = result
        return jsonify({'success': True})

    return jsonify({'error': t('error.unknown_field')}), 400

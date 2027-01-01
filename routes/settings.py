from flask import Blueprint, g, jsonify, redirect, url_for
from flask_login import current_user, login_required

from i18n import LANGUAGE_CHOICES, normalize_language, t
from models import db, invalidate_token_usage
from services.request_params import json_object

settings_bp = Blueprint('settings', __name__, url_prefix='/settings')

DEFAULT_THEME = 'dark'
DEFAULT_ACCENT_COLOR = 'mauve'

# Реестр тем оформления. Идентификаторы 'dark' (Catppuccin Mocha) и
# 'light' (Catppuccin Latte) сохранены для обратной совместимости с
# существующими базами и бэкапами.
THEMES = [
    {
        'id': 'dark',
        'key': 'settings.theme_dark',
        'scheme': 'dark',
        'bg': '#1e1e2e',
        'mantle': '#181825',
        'fg': '#cdd6f4',
        'dots': ('#cba6f7', '#89b4fa', '#a6e3a1'),
    },
    {
        'id': 'light',
        'key': 'settings.theme_light',
        'scheme': 'light',
        'bg': '#eff1f5',
        'mantle': '#e6e9ef',
        'fg': '#4c4f69',
        'dots': ('#8839ef', '#1e66f5', '#40a02b'),
    },
    {
        'id': 'gruvbox-dark',
        'key': 'settings.theme_gruvbox_dark',
        'scheme': 'dark',
        'bg': '#282828',
        'mantle': '#242424',
        'fg': '#ebdbb2',
        'dots': ('#fe8019', '#fabd2f', '#b8bb26'),
    },
    {
        'id': 'gruvbox-light',
        'key': 'settings.theme_gruvbox_light',
        'scheme': 'light',
        'bg': '#fbf1c7',
        'mantle': '#f2e5bc',
        'fg': '#3c3836',
        'dots': ('#af3a03', '#b57614', '#79740e'),
    },
    {
        'id': 'dracula',
        'key': 'settings.theme_dracula',
        'scheme': 'dark',
        'bg': '#282a36',
        'mantle': '#21222c',
        'fg': '#f8f8f2',
        'dots': ('#bd93f9', '#ff79c6', '#50fa7b'),
    },
    {
        'id': 'nord',
        'key': 'settings.theme_nord',
        'scheme': 'dark',
        'bg': '#2e3440',
        'mantle': '#272c36',
        'fg': '#eceff4',
        'dots': ('#88c0d0', '#81a1c1', '#a3be8c'),
    },
    {
        'id': 'tokyo-night',
        'key': 'settings.theme_tokyo_night',
        'scheme': 'dark',
        'bg': '#1a1b26',
        'mantle': '#16161e',
        'fg': '#c0caf5',
        'dots': ('#7aa2f7', '#bb9af7', '#73daca'),
    },
    {
        'id': 'rose-pine',
        'key': 'settings.theme_rose_pine',
        'scheme': 'dark',
        'bg': '#191724',
        'mantle': '#1f1d2e',
        'fg': '#e0def4',
        'dots': ('#ebbcba', '#c4a7e7', '#f6c177'),
    },
]

THEME_BY_ID = {item['id']: item for item in THEMES}
ALLOWED_THEME_IDS = list(THEME_BY_ID.keys())

# Идентификаторы акцентных слотов; подписи переводятся по ключам
# color.<id> в момент рендера (i18n), а сами оттенки адаптируются
# под выбранную тему в static/css/tokens.css.
ACCENT_COLORS = [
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

# Алиас для обратной совместимости
CATPPUCCIN_ACCENT_COLORS = ACCENT_COLORS

ALLOWED_COLOR_IDS = [c['id'] for c in ACCENT_COLORS]
ALLOWED_LANGUAGES = [c['code'] for c in LANGUAGE_CHOICES]


def resolve_theme(value):
    """Возвращает валидный id темы (с откатом на DEFAULT_THEME)."""
    if value and str(value) in THEME_BY_ID:
        return str(value)
    return DEFAULT_THEME


def resolve_accent(value):
    """Возвращает валидный id акцентного цвета."""
    if value and str(value) in ALLOWED_COLOR_IDS:
        return str(value)
    return DEFAULT_ACCENT_COLOR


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
    data = json_object()

    field = data.get('field')
    value = data.get('value')

    allowed_fields = {
        'display_name': lambda v: setattr(current_user, 'display_name', str(v).strip()[:80]),
        'show_name_to_ai': lambda v: setattr(current_user, 'show_name_to_ai', bool(v)),
        'personalization': lambda v: setattr(current_user, 'personalization', str(v).strip()[:5000]),
        'accent_color': lambda v: setattr(current_user, 'accent_color', str(v)) if str(v) in ALLOWED_COLOR_IDS else None,
        'theme': lambda v: setattr(current_user, 'theme', str(v)) if str(v) in ALLOWED_THEME_IDS else None,
        'language': _apply_language,
    }

    # field может прийти списком/словарём: проверка вхождения в словарь
    # роняла обработчик в 500 (unhashable type).
    if isinstance(field, str) and field in allowed_fields:
        # Эти поля участвуют в системном промпте: сохранённые токены
        # последней генерации становятся недействительными (план, этап 5).
        if field in ('display_name', 'show_name_to_ai', 'personalization', 'language'):
            invalidate_token_usage(user_id=current_user.id)
        result = allowed_fields[field](value)
        db.session.commit()
        if field == 'language' and result:
            # Cookie выставит after_request (app.persist_language_cookie).
            g.language_selected = result
        return jsonify({'success': True})

    return jsonify({'error': t('error.unknown_field')}), 400

from flask import Blueprint, jsonify, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy import or_

from i18n import t
from models import Character, character_stats_map
from services.search import escape_like

main_bp = Blueprint('main', __name__)


def _visible_characters_query(search_query):
    """Публичные + свои приватные; админ видит все."""
    if current_user.is_admin:
        query = Character.query
    else:
        query = Character.query.filter(
            or_(
                Character.is_private == False,  # noqa: E712 — выражение SQLAlchemy
                Character.creator_id == current_user.id
            )
        )

    if search_query:
        query = query.filter(
            or_(
                Character.name.ilike(f'%{escape_like(search_query)}%', escape='\\'),
                Character.behavior.ilike(f'%{escape_like(search_query)}%', escape='\\'),
                Character.appearance.ilike(f'%{escape_like(search_query)}%', escape='\\')
            )
        )

    return query.order_by(Character.created_at.desc())


@main_bp.route('/')
@login_required
def index():
    """Главная страница — сетка карточек персонажей."""
    search_query = request.args.get('search', '').strip()
    characters = _visible_characters_query(search_query).all()
    # Агрегаты одним набором групповых запросов вместо N+1 (аудит п. 45)
    char_stats = character_stats_map(c.id for c in characters)
    return render_template('main/index.html', characters=characters,
                           char_stats=char_stats, search_query=search_query,
                           nothing_found_text=t('main.nothing_found'))


@main_bp.route('/api/search_characters')
@login_required
def search_characters_api():
    """API для динамического поиска персонажей."""
    search_query = request.args.get('q', '').strip()
    characters = _visible_characters_query(search_query).all()
    stats = character_stats_map(c.id for c in characters)

    result = []
    for c in characters:
        result.append({
            'id': c.id,
            'name': c.name,
            'avatar_url': url_for('character.avatar', character_id=c.id) if c.avatar_filename else None,
            'appearance': c.appearance or '',
            'is_private': c.is_private,
            'creator': c.creator.username if c.creator else '',
            'total_chats': stats[c.id]['total_chats'],
            'rating': stats[c.id]['rating'],
        })

    return jsonify(result)

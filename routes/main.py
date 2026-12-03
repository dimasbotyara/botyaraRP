from flask import Blueprint, render_template, request, jsonify
from flask_login import login_required, current_user
from models import db, Character, User
from sqlalchemy import or_

main_bp = Blueprint('main', __name__)


@main_bp.route('/')
@login_required
def index():
    """Главная страница — сетка карточек персонажей."""
    search_query = request.args.get('search', '').strip()

    # Базовый запрос: публичные + свои приватные
    query = Character.query.filter(
        or_(
            Character.is_private == False,
            Character.creator_id == current_user.id
        )
    )

    # Если админ — видит все
    if current_user.is_admin:
        if search_query:
            query = Character.query.filter(
                or_(
                    Character.name.ilike(f'%{search_query}%'),
                    Character.behavior.ilike(f'%{search_query}%'),
                    Character.appearance.ilike(f'%{search_query}%')
                )
            )
        else:
            query = Character.query
    else:
        if search_query:
            query = query.filter(
                or_(
                    Character.name.ilike(f'%{search_query}%'),
                    Character.behavior.ilike(f'%{search_query}%'),
                    Character.appearance.ilike(f'%{search_query}%')
                )
            )

    characters = query.order_by(Character.created_at.desc()).all()

    return render_template('main/index.html', characters=characters, search_query=search_query)


@main_bp.route('/api/search_characters')
@login_required
def search_characters_api():
    """API для динамического поиска персонажей."""
    search_query = request.args.get('q', '').strip()

    query = Character.query.filter(
        or_(
            Character.is_private == False,
            Character.creator_id == current_user.id
        )
    )

    if current_user.is_admin:
        query = Character.query

    if search_query:
        query = query.filter(
            or_(
                Character.name.ilike(f'%{search_query}%'),
                Character.behavior.ilike(f'%{search_query}%'),
                Character.appearance.ilike(f'%{search_query}%')
            )
        )

    characters = query.order_by(Character.created_at.desc()).all()

    result = []
    for c in characters:
        result.append({
            'id': c.id,
            'name': c.name,
            'avatar_filename': c.avatar_filename,
            'appearance': c.appearance or '',
            'is_private': c.is_private,
            'creator': c.creator.username if c.creator else '',
            'total_chats': c.total_chats,
            'rating': c.rating,
        })

    return jsonify(result)

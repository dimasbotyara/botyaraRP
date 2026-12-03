from flask import Blueprint, render_template
from flask_login import current_user, login_required

from models import Character, User, character_stats_map, user_stats_map

profile_bp = Blueprint('profile', __name__, url_prefix='/profile')


@profile_bp.route('/<username>')
@login_required
def view(username):
    """Страница профиля пользователя."""
    user = User.query.filter_by(username=username.lower()).first_or_404()

    # Статистика — групповыми запросами (аудит п. 45)
    u_stats = user_stats_map([user.id])[user.id]

    # Персонажи пользователя (публичные, или все если смотришь сам/админ)
    if current_user.id == user.id or current_user.is_admin:
        characters = Character.query.filter_by(creator_id=user.id).order_by(Character.created_at.desc()).all()
    else:
        characters = Character.query.filter(
            Character.creator_id == user.id,
            Character.is_private == False  # noqa: E712 — выражение SQLAlchemy
        ).order_by(Character.created_at.desc()).all()

    # Рейтинг считается только по видимым персонажам (аудит п. 28)
    c_stats = character_stats_map(c.id for c in characters)
    total_rating = sum(s['rating'] for s in c_stats.values())

    stats = {
        'total_chats': u_stats['total_chats'],
        'total_messages': u_stats['total_messages'],
        'total_characters': len(characters),
        'total_rating': total_rating,
    }

    return render_template('profile/view.html', profile_user=user, stats=stats,
                           characters=characters, char_stats=c_stats)

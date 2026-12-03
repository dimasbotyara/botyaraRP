from flask import Blueprint, render_template, request
from flask_login import login_required

from models import Character, User, character_stats_map, user_stats_map

leaderboard_bp = Blueprint('leaderboard', __name__, url_prefix='/leaderboard')


@leaderboard_bp.route('/')
@login_required
def index():
    """Таблицы лидеров. Агрегаты — групповыми запросами (аудит п. 45),
    приватные персонажи исключены (аудит п. 28)."""
    sort_users_by = request.args.get('sort_users', 'messages')  # 'messages' или 'chats'
    sort_chars_by = request.args.get('sort_chars', 'chats')  # 'chats', 'messages', 'rating'

    # --- Лидерборд пользователей ---
    users = User.query.all()
    u_stats = user_stats_map(u.id for u in users)

    user_stats = [{
        'username': user.username,
        'display_name': user.get_display_name(),
        'total_chats': u_stats[user.id]['total_chats'],
        'total_messages': u_stats[user.id]['total_messages'],
        'created_at': user.created_at,
    } for user in users]

    if sort_users_by == 'chats':
        user_stats.sort(key=lambda x: x['total_chats'], reverse=True)
    else:
        user_stats.sort(key=lambda x: x['total_messages'], reverse=True)

    # --- Лидерборд персонажей (только публичные) ---
    characters = Character.query.filter_by(is_private=False).all()
    c_stats = character_stats_map(c.id for c in characters)

    char_stats = [{
        'id': char.id,
        'name': char.name,
        'avatar_filename': char.avatar_filename,
        'is_private': char.is_private,
        'creator': char.creator.username if char.creator else '?',
        'total_chats': c_stats[char.id]['total_chats'],
        'total_messages': c_stats[char.id]['total_messages'],
        'rating': c_stats[char.id]['rating'],
    } for char in characters]

    if sort_chars_by == 'messages':
        char_stats.sort(key=lambda x: x['total_messages'], reverse=True)
    elif sort_chars_by == 'rating':
        char_stats.sort(key=lambda x: x['rating'], reverse=True)
    else:
        char_stats.sort(key=lambda x: x['total_chats'], reverse=True)

    return render_template('leaderboard/index.html',
                           user_stats=user_stats,
                           char_stats=char_stats,
                           sort_users_by=sort_users_by,
                           sort_chars_by=sort_chars_by)

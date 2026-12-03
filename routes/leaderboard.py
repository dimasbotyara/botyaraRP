from flask import Blueprint, render_template, request
from flask_login import login_required
from models import db, User, Character, Chat, Message
from sqlalchemy import func

leaderboard_bp = Blueprint('leaderboard', __name__, url_prefix='/leaderboard')


@leaderboard_bp.route('/')
@login_required
def index():
    """Таблицы лидеров."""
    sort_users_by = request.args.get('sort_users', 'messages')  # 'messages' или 'chats'
    sort_chars_by = request.args.get('sort_chars', 'chats')  # 'chats', 'messages', 'rating'

    # --- Лидерборд пользователей ---
    users = User.query.all()

    user_stats = []
    for user in users:
        total_chats = Chat.query.filter_by(user_id=user.id).count()
        total_messages = 0
        for chat in Chat.query.filter_by(user_id=user.id).all():
            total_messages += Message.query.filter_by(chat_id=chat.id, role='user').count()

        user_stats.append({
            'username': user.username,
            'display_name': user.get_display_name(),
            'total_chats': total_chats,
            'total_messages': total_messages,
            'created_at': user.created_at,
        })

    if sort_users_by == 'chats':
        user_stats.sort(key=lambda x: x['total_chats'], reverse=True)
    else:
        user_stats.sort(key=lambda x: x['total_messages'], reverse=True)

    # --- Лидерборд персонажей ---
    characters = Character.query.filter_by(is_private=False).all()

    char_stats = []
    for char in characters:
        total_chats = Chat.query.filter_by(character_id=char.id).count()
        total_messages = 0
        total_rating = 0
        for chat in Chat.query.filter_by(character_id=char.id).all():
            total_messages += Message.query.filter_by(chat_id=chat.id).count()
            for msg in Message.query.filter_by(chat_id=chat.id, role='assistant').all():
                total_rating += msg.rating

        char_stats.append({
            'id': char.id,
            'name': char.name,
            'avatar_filename': char.avatar_filename,
            'is_private': char.is_private,
            'creator': char.creator.username if char.creator else '?',
            'total_chats': total_chats,
            'total_messages': total_messages,
            'rating': total_rating,
        })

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

from flask import Blueprint, render_template
from flask_login import login_required
from models import db, User, Character, Chat, Message
from sqlalchemy import or_

profile_bp = Blueprint('profile', __name__, url_prefix='/profile')


@profile_bp.route('/<username>')
@login_required
def view(username):
    """Страница профиля пользователя."""
    user = User.query.filter_by(username=username.lower()).first_or_404()

    # Статистика
    total_chats = Chat.query.filter_by(user_id=user.id).count()
    total_messages = 0
    for chat in Chat.query.filter_by(user_id=user.id).all():
        total_messages += Message.query.filter_by(chat_id=chat.id, role='user').count()

    # Персонажи пользователя (публичные, или свои если смотришь сам)
    from flask_login import current_user
    if current_user.id == user.id or current_user.is_admin:
        characters = Character.query.filter_by(creator_id=user.id).order_by(Character.created_at.desc()).all()
    else:
        characters = Character.query.filter(
            Character.creator_id == user.id,
            Character.is_private == False
        ).order_by(Character.created_at.desc()).all()

    # Суммарный рейтинг полученный персонажами
    total_rating = 0
    for char in Character.query.filter_by(creator_id=user.id).all():
        for chat in Chat.query.filter_by(character_id=char.id).all():
            for msg in Message.query.filter_by(chat_id=chat.id, role='assistant').all():
                total_rating += msg.rating

    stats = {
        'total_chats': total_chats,
        'total_messages': total_messages,
        'total_characters': len(characters),
        'total_rating': total_rating,
    }

    return render_template('profile/view.html', profile_user=user, stats=stats, characters=characters)

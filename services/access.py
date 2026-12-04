"""Единая политика доступа (аудит п. 3 и 32).

Здесь собраны проверки, которые раньше были размазаны по роутам:
- активный бан (по аккаунту и по последнему IP);
- доступ к персонажу с учётом приватности.

Про бан по IP: бан IP действует на всех пользователей, чей последний
IP совпадает с забаненным (общий NAT/прокси может задеть нескольких
людей). Это осознанное поведение — оно описано в README и в подсказке
формы бана в админке.
"""
from flask import jsonify, render_template
from flask_login import current_user

from i18n import t


def can_access_character(character, user=None):
    """Приватного персонажа видят только создатель и админ."""
    user = user or current_user
    if not character.is_private:
        return True
    return character.creator_id == user.id or user.is_admin


def get_active_ban(user=None):
    user = user or current_user
    return user.is_banned()


def ban_guard(json=True):
    """Возвращает готовый ответ-отказ, если пользователь забанен, иначе None.

    json=True — для fetch/JSON endpoints; json=False — страница бана
    для обычных форм.
    """
    ban = get_active_ban()
    if not ban:
        return None
    if json:
        return jsonify({'error': t('error.account_banned')}), 403
    return render_template('auth/banned.html', ban=ban), 403

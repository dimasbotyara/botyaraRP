from datetime import datetime
from urllib.parse import urlsplit

from flask import Blueprint, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required, login_user, logout_user

from forms import LoginForm, RegisterForm
from i18n import normalize_language, set_locale_override, t
from models import Ban, SiteSettings, User, db
from services.log_service import log_activity
from services.rate_limit import login_limiter

auth_bp = Blueprint('auth', __name__, url_prefix='/auth')


# Страницы входа: ссылки ?lang=ru / ?lang=en переключают язык ДО входа.
# Cookie выставляет app.persist_language_cookie — единственное место, где
# это делается (иначе Set-Cookie сессии затирает значение).
@auth_bp.before_request
def _pick_language_before_login():
    code = normalize_language(request.args.get('lang'))
    if code:
        set_locale_override(code)




def check_ip_ban(ip):
    """Проверяет, забанен ли IP."""
    now = datetime.utcnow()
    ban = Ban.query.filter(
        Ban.banned_ip == ip,
        ((Ban.expires_at > now) | (Ban.is_permanent))
    ).first()
    return ban


def safe_next_url(next_page):
    """Только локальные пути: без //host, обратных слэшей и управляющих символов."""
    if (next_page and next_page.startswith('/')
            and not next_page.startswith('//') and '\\' not in next_page
            and not any(ord(c) < 32 or ord(c) == 127 for c in next_page)
            and not urlsplit(next_page).netloc):
        return next_page
    return url_for('main.index')


@auth_bp.route('/register', methods=['GET', 'POST'])
def register():
    if current_user.is_authenticated:
        return redirect(url_for('main.index'))

    # Проверяем бан по IP
    ip = request.remote_addr
    ban = check_ip_ban(ip)
    if ban:
        return render_template('auth/banned.html', ban=ban), 403

    form = RegisterForm()
    if form.validate_on_submit():
        username = form.username.data.strip().lower()
        password = form.password.data

        # Проверяем существует ли уже
        existing = User.query.filter_by(username=username).first()
        if existing:
            flash(t('flash.username_taken'), 'error')
            return render_template('auth/register.html', form=form)

        # Создаём пользователя. Авто-админа по имени нет (аудит п. 4):
        # права выдаёт только список admins.txt — если ник вписан туда,
        # пользователь становится администратором сразу при регистрации.
        from services.admin_service import is_admin_in_file
        user = User(username=username)
        user.set_password(password)
        user.display_name = username
        user.last_ip = ip
        user.is_admin = is_admin_in_file(username)

        # Устанавливаем дефолтный лимит токенов
        settings = SiteSettings.get_settings()
        user.token_limit_per_hour = settings.default_token_limit

        db.session.add(user)
        db.session.commit()

        log_activity(
            f'Новый пользователь зарегистрирован: {username}'
            + (' (администратор из admins.txt)' if user.is_admin else ''),
            level='action',
            category='auth')

        # Автоматический вход
        login_user(user, remember=True)
        return redirect(url_for('main.index'))

    return render_template('auth/register.html', form=form)


@auth_bp.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('main.index'))

    # Проверяем бан по IP
    ip = request.remote_addr
    ban = check_ip_ban(ip)
    if ban:
        return render_template('auth/banned.html', ban=ban), 403

    form = LoginForm()
    if form.validate_on_submit():
        username = form.username.data.strip().lower()
        password = form.password.data

        # Ограничение перебора паролей (аудит п. 31): ключ IP+логин.
        limit = current_app.config['LOGIN_ATTEMPT_LIMIT']
        window = current_app.config['LOGIN_ATTEMPT_WINDOW']
        rate_key = f'{ip}|{username}'
        if login_limiter.is_limited(rate_key, limit, window):
            retry = login_limiter.retry_after(rate_key, window)
            flash(t('flash.too_many_attempts', retry=retry), 'error')
            log_activity(f'Лимит попыток входа: {username}', level='warn', category='auth')
            response = render_template('auth/login.html', form=form)
            return response, 429, {'Retry-After': str(retry)}

        user = User.query.filter_by(username=username).first()
        if user and user.check_password(password):
            # Проверяем бан по аккаунту
            active_ban = user.is_banned()
            if active_ban:
                return render_template('auth/banned.html', ban=active_ban), 403

            login_limiter.reset(rate_key)

            # Обновляем IP
            user.last_ip = ip
            db.session.commit()

            login_user(user, remember=True)
            log_activity(
                f'Вход в аккаунт: {username}',
                level='info',
                category='auth')
            return redirect(safe_next_url(request.args.get('next')))
        else:
            login_limiter.hit(rate_key, window)
            flash(t('flash.invalid_credentials'), 'error')
            log_activity(
                f'Неудачная попытка входа: {username}',
                level='warn',
                category='auth')

    return render_template('auth/login.html', form=form)


@auth_bp.route('/logout', methods=['POST'])
@login_required
def logout():
    """Выход только POST-запросом с CSRF-токеном (аудит п. 31)."""
    logout_user()
    return redirect(url_for('auth.login'))

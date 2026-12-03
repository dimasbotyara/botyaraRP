from flask import Blueprint, render_template, redirect, url_for, request, flash
from flask_login import login_user, logout_user, login_required, current_user
from models import db, User, Ban, SiteSettings
from forms import RegisterForm, LoginForm
from config import Config
from datetime import datetime
from urllib.parse import urlsplit
from services.log_service import log_activity

auth_bp = Blueprint('auth', __name__, url_prefix='/auth')


def check_ip_ban(ip):
    """Проверяет, забанен ли IP."""
    now = datetime.utcnow()
    ban = Ban.query.filter(
        Ban.banned_ip == ip,
        ((Ban.expires_at > now) | (Ban.is_permanent))
    ).first()
    return ban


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
            flash('Этот логин уже занят', 'error')
            return render_template('auth/register.html', form=form)

        # Создаём пользователя
        user = User(username=username)
        user.set_password(password)
        user.display_name = username
        user.last_ip = ip

        # Проверяем, это админ?
        if username == Config.ADMIN_USERNAME:
            user.is_admin = True

        # Устанавливаем дефолтный лимит токенов
        settings = SiteSettings.get_settings()
        user.token_limit_per_hour = settings.default_token_limit

        db.session.add(user)
        db.session.commit()

        log_activity(
            f'Новый пользователь зарегистрирован: {username}',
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

        user = User.query.filter_by(username=username).first()
        if user and user.check_password(password):
            # Проверяем бан по аккаунту
            active_ban = user.is_banned()
            if active_ban:
                return render_template('auth/banned.html', ban=active_ban), 403

            # Обновляем IP
            user.last_ip = ip
            db.session.commit()

            login_user(user, remember=True)
            log_activity(
                f'Вход в аккаунт: {username}',
                level='info',
                category='auth')
            next_page = request.args.get('next')
            # Only same-origin absolute paths are allowed, never //host or backslashes.
            safe_next = (next_page and next_page.startswith('/')
                         and not next_page.startswith('//') and '\\' not in next_page
                         and not any(ord(c) < 32 or ord(c) == 127 for c in next_page)
                         and not urlsplit(next_page).netloc)
            return redirect(next_page if safe_next else url_for('main.index'))
        else:
            flash('Неверный логин или пароль', 'error')
            log_activity(
                f'Неудачная попытка входа: {username}',
                level='warn',
                category='auth')

    return render_template('auth/login.html', form=form)


@auth_bp.route('/logout')
@login_required
def logout():
    logout_user()
    return redirect(url_for('auth.login'))

import logging
from datetime import timedelta

from flask import current_app, g, has_app_context
from flask_login import UserMixin
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import func, select
from werkzeug.security import check_password_hash, generate_password_hash

from i18n import t
from services.timeutils import utcnow

db = SQLAlchemy()
logger = logging.getLogger(__name__)


class SiteSettings(db.Model):
    __tablename__ = 'site_settings'
    id = db.Column(db.Integer, primary_key=True)
    site_name = db.Column(db.String(200), default='botyaraRP')
    lm_studio_host = db.Column(db.String(200), default='127.0.0.1')
    lm_studio_port = db.Column(db.Integer, default=1234)
    rp_model = db.Column(db.String(200), default='')
    vision_model = db.Column(db.String(200), default='')
    vision_enabled = db.Column(db.Boolean, default=False)
    global_system_prompt = db.Column(db.Text, default='Ты — ролплей-персонаж. Отвечай в стиле своего персонажа, будь креативным и интересным.')
    default_token_limit = db.Column(db.Integer, default=32000)
    # Бюджет контекста модели и резерв под ответ (аудит п. 22)
    context_size = db.Column(db.Integer, default=8000)
    max_response_tokens = db.Column(db.Integer, default=2048)
    # Параметры сэмплинга (план, этап 5): раньше temperature была
    # захардкожена в llm_service. top_p = None — не отправлять параметр.
    temperature = db.Column(db.Float, default=0.8)
    top_p = db.Column(db.Float, nullable=True)

    _CACHE_KEY = 'site_settings_cache'

    @staticmethod
    def get_settings():
        """Настройки сайта, привязанные к текущей сессии БД.

        В рамках одного запроса/контекста объект кешируется в flask.g,
        чтобы контекстный процессор, роуты и сервисы не делали повторных
        запросов. Межзапросный кеш снапшота значений — get_cached_values().
        """
        if has_app_context():
            cached = getattr(g, '_site_settings', None)
            if cached is not None:
                return cached
        settings = SiteSettings.query.first()
        if not settings:
            settings = SiteSettings()
            db.session.add(settings)
            db.session.commit()
        if has_app_context():
            g._site_settings = settings
        return settings

    @staticmethod
    def get_cached_values():
        """Снапшот значений настроек с кешем в рамках приложения.

        Используется контекстным процессором, чтобы не ходить в БД на
        каждом запросе. Инвалидируется при сохранении настроек и
        восстановлении бэкапа (invalidate_cache).
        """
        if not has_app_context():
            return SiteSettings.get_settings().__dict__
        cache = current_app.extensions.setdefault(SiteSettings._CACHE_KEY, {})
        values = cache.get('values')
        if values is None:
            s = SiteSettings.get_settings()
            values = {c.name: getattr(s, c.name) for c in SiteSettings.__table__.columns}
            cache['values'] = values
        return values

    @staticmethod
    def invalidate_cache():
        if has_app_context():
            current_app.extensions.pop(SiteSettings._CACHE_KEY, None)
            g.pop('_site_settings', None)


class User(UserMixin, db.Model):
    __tablename__ = 'users'
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(256), nullable=False)
    display_name = db.Column(db.String(80), default='')
    show_name_to_ai = db.Column(db.Boolean, default=True)
    personalization = db.Column(db.Text, default='')
    accent_color = db.Column(db.String(30), default='mauve')
    theme = db.Column(db.String(40), default='dark')
    # Язык интерфейса: 'ru', 'en' или None — «не выбран явно». При None
    # язык определяется по cookie и Accept-Language браузера (i18n.get_locale).
    language = db.Column(db.String(5), nullable=True, default=None)
    token_limit_per_hour = db.Column(db.Integer, default=32000)
    tokens_used_this_hour = db.Column(db.Integer, default=0)
    token_usage_reset_at = db.Column(db.DateTime, default=utcnow)
    last_ip = db.Column(db.String(45), default='')
    is_admin = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=utcnow)

    # Связи
    characters = db.relationship('Character', backref='creator', lazy='dynamic')
    chats = db.relationship('Chat', backref='user', lazy='dynamic')

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    def get_display_name(self):
        return self.display_name if self.display_name else self.username

    def is_banned(self):
        now = utcnow()
        conditions = [
            Ban.user_id == self.id
        ]
        if self.last_ip:
            conditions.append(Ban.banned_ip == self.last_ip)

        active_ban = Ban.query.filter(
            db.or_(*conditions),
            db.or_(
                Ban.expires_at > now,
                Ban.is_permanent == True  # noqa: E712 — выражение SQLAlchemy
            )
        ).first()
        return active_ban

    @property
    def current_tokens_used(self):
        """Актуальное число использованных токенов за текущий час."""
        now = utcnow()
        if self.token_usage_reset_at is None or now > self.token_usage_reset_at:
            return 0
        return self.tokens_used_this_hour or 0

    def check_token_limit(self):
        if has_app_context() and not current_app.config.get('TOKEN_LIMIT_ENABLED', False):
            return True
        now = utcnow()
        if self.token_usage_reset_at is None or now > self.token_usage_reset_at:
            self.tokens_used_this_hour = 0
            self.token_usage_reset_at = now + timedelta(hours=1)
            db.session.commit()
        return (self.tokens_used_this_hour or 0) < (self.token_limit_per_hour or 0)

    def use_tokens(self, count):
        if not count or count <= 0:
            return
        now = utcnow()
        if self.token_usage_reset_at is None or now > self.token_usage_reset_at:
            self.tokens_used_this_hour = 0
            self.token_usage_reset_at = now + timedelta(hours=1)
        self.tokens_used_this_hour = (self.tokens_used_this_hour or 0) + count
        db.session.commit()

    @property
    def total_messages(self):
        return db.session.query(func.count(Message.id)).join(
            Chat, Message.chat_id == Chat.id
        ).filter(Chat.user_id == self.id, Message.role == 'user').scalar() or 0

    @property
    def total_chats(self):
        return self.chats.count()


class Ban(db.Model):
    __tablename__ = 'bans'
    # Проверка бана идёт на каждом запросе (User.is_banned) — индексируем
    # оба ключа поиска.
    __table_args__ = (
        db.Index('ix_bans_user_id', 'user_id'),
        db.Index('ix_bans_banned_ip', 'banned_ip'),
    )
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    banned_ip = db.Column(db.String(45), default='')
    reason = db.Column(db.String(500), default='')
    is_permanent = db.Column(db.Boolean, default=False)
    expires_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=utcnow)
    banned_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)

    # Relationships с явным указанием foreign_keys
    user = db.relationship('User', foreign_keys=[user_id], backref=db.backref('bans_received', lazy='dynamic'))
    banned_by_user = db.relationship('User', foreign_keys=[banned_by])

    def is_active(self):
        if self.is_permanent:
            return True
        return self.expires_at and self.expires_at > utcnow()

    def time_remaining(self):
        if self.is_permanent:
            return t('ban.forever')
        if self.expires_at:
            remaining = self.expires_at - utcnow()
            if remaining.total_seconds() <= 0:
                return t('ban.expired')
            days = remaining.days
            hours, rem = divmod(remaining.seconds, 3600)
            minutes, seconds = divmod(rem, 60)
            parts = []
            if days > 0:
                parts.append(t('ban.days', n=days))
            if hours > 0:
                parts.append(t('ban.hours', n=hours))
            if minutes > 0:
                parts.append(t('ban.minutes', n=minutes))
            if seconds > 0:
                parts.append(t('ban.seconds', n=seconds))
            return " ".join(parts) if parts else t('ban.less_than_second')
        return t('ban.unknown')


class Character(db.Model):
    __tablename__ = 'characters'
    # Главная и профиль: «публичные/свои персонажи, новые сверху».
    __table_args__ = (
        db.Index('ix_characters_creator_private_created', 'creator_id', 'is_private', 'created_at'),
    )
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    avatar_filename = db.Column(db.String(256), default='')
    first_message = db.Column(db.Text, default='')
    behavior = db.Column(db.Text, default='')  # Системный промпт персонажа
    appearance = db.Column(db.Text, default='')  # Внешность (генерируется vision)
    is_private = db.Column(db.Boolean, default=False)
    creator_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow)

    chats = db.relationship('Chat', backref='character', lazy='dynamic')

    @property
    def total_chats(self):
        return self.chats.count()

    @property
    def total_messages(self):
        return db.session.query(func.count(Message.id)).join(
            Chat, Message.chat_id == Chat.id
        ).filter(Chat.character_id == self.id).scalar() or 0

    @property
    def rating(self):
        return db.session.query(func.coalesce(func.sum(Message.rating), 0)).join(
            Chat, Message.chat_id == Chat.id
        ).filter(Chat.character_id == self.id, Message.role == 'assistant').scalar() or 0


class Chat(db.Model):
    __tablename__ = 'chats'
    # Страница персонажа: чаты пользователя с персонажем, свежие сверху.
    __table_args__ = (
        db.Index('ix_chats_user_character_updated', 'user_id', 'character_id', 'updated_at'),
    )
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), default='')
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    character_id = db.Column(db.Integer, db.ForeignKey('characters.id'), nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow)

    messages = db.relationship('Message', backref='chat', lazy='dynamic', order_by='Message.created_at')

    @property
    def message_count(self):
        return self.messages.count()


class Message(db.Model):
    __tablename__ = 'messages'
    # История чата читается целиком в порядке создания — покрывающий индекс.
    __table_args__ = (
        db.Index('ix_messages_chat_created', 'chat_id', 'created_at'),
    )
    id = db.Column(db.Integer, primary_key=True)
    chat_id = db.Column(db.Integer, db.ForeignKey('chats.id'), nullable=False)
    role = db.Column(db.String(20), nullable=False)  # 'user', 'assistant', 'system'
    content = db.Column(db.Text, nullable=False)
    rating = db.Column(db.Integer, default=0)  # Для лайков/дизлайков: +1 или -1 или 0
    is_cancelled = db.Column(db.Boolean, default=False)  # Генерация была отменена
    is_greeting = db.Column(db.Boolean, default=False)  # Приветствие персонажа (аудит п. 24)
    # Свайпы вариантов ответа: альтернативные ответы модели на тот же ход
    # пользователя. Первый (основной) вариант — variant_of = NULL, каждый
    # следующий указывает на него. В контекст модели попадает только
    # выбранный вариант.
    variant_of = db.Column(db.Integer, db.ForeignKey('messages.id'), nullable=True, index=True)
    created_at = db.Column(db.DateTime, default=utcnow)
    # Фактическое использование токенов по данным модели (план, этап 5):
    # заполняется, когда API прислал usage в потоке. NULL — значения нет
    # (старые данные, обрыв генерации, сервер без usage): индикатор контекста
    # в этом случае показывает приблизительную оценку с символом «≈».
    prompt_tokens = db.Column(db.Integer, nullable=True)
    completion_tokens = db.Column(db.Integer, nullable=True)


def invalidate_token_usage(*, chat_id=None, character_id=None, user_id=None, everywhere=False):
    """Сбрасывает сохранённые токены модели после изменений промпта (план, этап 5).

    prompt/completion_tokens сообщены моделью для конкретного состояния промпта:
    правка сообщений, персонажа или настроек делает их устаревшими, и индикатор
    возвращается к оценке «≈» до следующей генерации. Фактическая экономия
    (use_tokens) при этом не затрагивается — считаются только маркеры точности.

    Вызывать перед db.session.commit() вызывающего маршрута.
    """
    query = Message.query
    if chat_id is not None:
        query = query.filter(Message.chat_id == chat_id)
    elif character_id is not None:
        query = query.filter(Message.chat_id.in_(
            select(Chat.id).where(Chat.character_id == character_id)))
    elif user_id is not None:
        query = query.filter(Message.chat_id.in_(
            select(Chat.id).where(Chat.user_id == user_id)))
    elif not everywhere:
        return
    query.update({'prompt_tokens': None, 'completion_tokens': None},
                 synchronize_session=False)


def character_stats_map(character_ids):
    """Агрегаты персонажей одним набором групповых запросов (аудит п. 45).

    Возвращает {character_id: {'total_chats', 'total_messages', 'rating'}}.
    """
    ids = list(character_ids)
    stats = {cid: {'total_chats': 0, 'total_messages': 0, 'rating': 0} for cid in ids}
    if not ids:
        return stats

    for cid, count in db.session.query(Chat.character_id, func.count(Chat.id)).filter(
            Chat.character_id.in_(ids)).group_by(Chat.character_id):
        stats[cid]['total_chats'] = count

    for cid, count in db.session.query(Chat.character_id, func.count(Message.id)).join(
            Message, Message.chat_id == Chat.id).filter(
            Chat.character_id.in_(ids)).group_by(Chat.character_id):
        stats[cid]['total_messages'] = count

    for cid, rating in db.session.query(Chat.character_id, func.coalesce(func.sum(Message.rating), 0)).join(
            Message, Message.chat_id == Chat.id).filter(
            Chat.character_id.in_(ids), Message.role == 'assistant').group_by(Chat.character_id):
        stats[cid]['rating'] = rating or 0

    return stats


def chat_message_count_map(chat_ids):
    """Число сообщений по чатам одним групповым запросом.

    Заменяет поштучный ``chat.message_count`` в сайдбаре и поиске чатов,
    который давал N+1 запросов на страницу.
    """
    ids = list(chat_ids)
    if not ids:
        return {}
    return dict(
        db.session.query(Message.chat_id, func.count(Message.id))
        .filter(Message.chat_id.in_(ids))
        .group_by(Message.chat_id)
        .all()
    )


def user_stats_map(user_ids):
    """Агрегаты пользователей групповыми запросами (аудит п. 45).

    Возвращает {user_id: {'total_chats', 'total_messages'}};
    total_messages считает только сообщения пользователя.
    """
    ids = list(user_ids)
    stats = {uid: {'total_chats': 0, 'total_messages': 0} for uid in ids}
    if not ids:
        return stats

    for uid, count in db.session.query(Chat.user_id, func.count(Chat.id)).filter(
            Chat.user_id.in_(ids)).group_by(Chat.user_id):
        stats[uid]['total_chats'] = count

    for uid, count in db.session.query(Chat.user_id, func.count(Message.id)).join(
            Message, Message.chat_id == Chat.id).filter(
            Chat.user_id.in_(ids), Message.role == 'user').group_by(Chat.user_id):
        stats[uid]['total_messages'] = count

    return stats


class ActivityLog(db.Model):
    __tablename__ = 'activity_logs'
    # Журнал: свежие сверху и фильтры по категории/уровню.
    __table_args__ = (
        db.Index('ix_activity_logs_created_at', 'created_at'),
        db.Index('ix_activity_logs_category_level', 'category', 'level'),
    )
    id = db.Column(db.Integer, primary_key=True)
    level = db.Column(db.String(10), default='info')  # info, warn, error, action
    category = db.Column(db.String(50), default='system')  # auth, chat, character, admin, system
    message = db.Column(db.Text, nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    ip_address = db.Column(db.String(45), default='')
    created_at = db.Column(db.DateTime, default=utcnow)

    user = db.relationship('User', foreign_keys=[user_id])

    @staticmethod
    def log(message, level='info', category='system', user_id=None, ip_address=''):
        entry = ActivityLog(
            level=level,
            category=category,
            message=message,
            user_id=user_id,
            ip_address=ip_address
        )
        db.session.add(entry)
        try:
            db.session.commit()
        except Exception:
            db.session.rollback()
            # Сбой записи лога не должен тонуть молча (аудит п. 49).
            logger.exception('Не удалось записать лог активности: %s', message)

from datetime import datetime, timedelta
from flask_sqlalchemy import SQLAlchemy
from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash

db = SQLAlchemy()


class SiteSettings(db.Model):
    __tablename__ = 'site_settings'
    id = db.Column(db.Integer, primary_key=True)
    site_name = db.Column(db.String(200), default='AI Roleplay')
    lm_studio_host = db.Column(db.String(200), default='127.0.0.1')
    lm_studio_port = db.Column(db.Integer, default=1234)
    rp_model = db.Column(db.String(200), default='')
    vision_model = db.Column(db.String(200), default='')
    vision_enabled = db.Column(db.Boolean, default=False)
    global_system_prompt = db.Column(db.Text, default='Ты — ролплей-персонаж. Отвечай в стиле своего персонажа, будь креативным и интересным.')
    default_token_limit = db.Column(db.Integer, default=32000)

    @staticmethod
    def get_settings():
        settings = SiteSettings.query.first()
        if not settings:
            settings = SiteSettings()
            db.session.add(settings)
            db.session.commit()
        return settings


class User(UserMixin, db.Model):
    __tablename__ = 'users'
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(256), nullable=False)
    display_name = db.Column(db.String(80), default='')
    show_name_to_ai = db.Column(db.Boolean, default=True)
    personalization = db.Column(db.Text, default='')
    accent_color = db.Column(db.String(30), default='mauve')
    theme = db.Column(db.String(10), default='dark')  # 'dark' или 'light'
    token_limit_per_hour = db.Column(db.Integer, default=32000)
    tokens_used_this_hour = db.Column(db.Integer, default=0)
    token_usage_reset_at = db.Column(db.DateTime, default=datetime.utcnow)
    last_ip = db.Column(db.String(45), default='')
    is_admin = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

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
        now = datetime.utcnow()
        conditions = [
            Ban.user_id == self.id
        ]
        if self.last_ip:
            conditions.append(Ban.banned_ip == self.last_ip)

        active_ban = Ban.query.filter(
            db.or_(*conditions),
            db.or_(
                Ban.expires_at > now,
                Ban.is_permanent == True
            )
        ).first()
        return active_ban

    def check_token_limit(self):
        now = datetime.utcnow()
        if self.token_usage_reset_at is None or now > self.token_usage_reset_at:
            self.tokens_used_this_hour = 0
            self.token_usage_reset_at = now + timedelta(hours=1)
            db.session.commit()
        return self.tokens_used_this_hour < self.token_limit_per_hour

    def use_tokens(self, count):
        now = datetime.utcnow()
        if self.token_usage_reset_at is None or now > self.token_usage_reset_at:
            self.tokens_used_this_hour = 0
            self.token_usage_reset_at = now + timedelta(hours=1)
        self.tokens_used_this_hour += count
        db.session.commit()

    @property
    def total_messages(self):
        count = 0
        for chat in self.chats:
            count += Message.query.filter_by(chat_id=chat.id, role='user').count()
        return count

    @property
    def total_chats(self):
        return self.chats.count()


class Ban(db.Model):
    __tablename__ = 'bans'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    banned_ip = db.Column(db.String(45), default='')
    reason = db.Column(db.String(500), default='')
    is_permanent = db.Column(db.Boolean, default=False)
    expires_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    banned_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)

    # Relationships с явным указанием foreign_keys
    user = db.relationship('User', foreign_keys=[user_id], backref=db.backref('bans_received', lazy='dynamic'))
    banned_by_user = db.relationship('User', foreign_keys=[banned_by])

    def is_active(self):
        if self.is_permanent:
            return True
        return self.expires_at and self.expires_at > datetime.utcnow()

    def time_remaining(self):
        if self.is_permanent:
            return "Навсегда"
        if self.expires_at:
            remaining = self.expires_at - datetime.utcnow()
            if remaining.total_seconds() <= 0:
                return "Истёк"
            days = remaining.days
            hours, rem = divmod(remaining.seconds, 3600)
            minutes, seconds = divmod(rem, 60)
            parts = []
            if days > 0:
                parts.append(f"{days}д")
            if hours > 0:
                parts.append(f"{hours}ч")
            if minutes > 0:
                parts.append(f"{minutes}м")
            if seconds > 0:
                parts.append(f"{seconds}с")
            return " ".join(parts) if parts else "Меньше секунды"
        return "Неизвестно"


class Character(db.Model):
    __tablename__ = 'characters'
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    avatar_filename = db.Column(db.String(256), default='')
    first_message = db.Column(db.Text, default='')
    behavior = db.Column(db.Text, default='')  # Системный промпт персонажа
    appearance = db.Column(db.Text, default='')  # Внешность (генерируется vision)
    is_private = db.Column(db.Boolean, default=False)
    creator_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    chats = db.relationship('Chat', backref='character', lazy='dynamic')

    @property
    def total_chats(self):
        return self.chats.count()

    @property
    def total_messages(self):
        count = 0
        for chat in self.chats:
            count += Message.query.filter_by(chat_id=chat.id).count()
        return count

    @property
    def rating(self):
        total = 0
        for chat in self.chats:
            for msg in Message.query.filter_by(chat_id=chat.id, role='assistant').all():
                total += msg.rating
        return total


class Chat(db.Model):
    __tablename__ = 'chats'
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), default='')
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    character_id = db.Column(db.Integer, db.ForeignKey('characters.id'), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    messages = db.relationship('Message', backref='chat', lazy='dynamic', order_by='Message.created_at')

    @property
    def message_count(self):
        return self.messages.count()


class Message(db.Model):
    __tablename__ = 'messages'
    id = db.Column(db.Integer, primary_key=True)
    chat_id = db.Column(db.Integer, db.ForeignKey('chats.id'), nullable=False)
    role = db.Column(db.String(20), nullable=False)  # 'user', 'assistant', 'system'
    content = db.Column(db.Text, nullable=False)
    rating = db.Column(db.Integer, default=0)  # Для лайков/дизлайков: +1 или -1 или 0
    is_cancelled = db.Column(db.Boolean, default=False)  # Генерация была отменена
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

class ActivityLog(db.Model):
    __tablename__ = 'activity_logs'
    id = db.Column(db.Integer, primary_key=True)
    level = db.Column(db.String(10), default='info')  # info, warn, error, action
    category = db.Column(db.String(50), default='system')  # auth, chat, character, admin, system
    message = db.Column(db.Text, nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    ip_address = db.Column(db.String(45), default='')
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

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

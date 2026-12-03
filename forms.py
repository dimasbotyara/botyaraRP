from flask_wtf import FlaskForm
from flask_wtf.file import FileAllowed, FileField
from wtforms import BooleanField, IntegerField, PasswordField, SelectField, StringField, SubmitField, TextAreaField
from wtforms.validators import DataRequired, Length, NumberRange, Optional, ValidationError

from models import User


class RegisterForm(FlaskForm):
    username = StringField('Логин', validators=[
        DataRequired(message='Введите логин'),
        Length(min=3, max=80, message='Логин должен быть от 3 до 80 символов')
    ])
    password = PasswordField('Пароль', validators=[
        DataRequired(message='Введите пароль'),
        Length(min=8, max=128, message='Пароль должен быть от 8 до 128 символов')
    ])
    submit = SubmitField('Зарегистрироваться')

    def validate_username(self, field):
        if User.query.filter_by(username=field.data.strip().lower()).first():
            raise ValidationError('Этот логин уже занят')


class LoginForm(FlaskForm):
    username = StringField('Логин', validators=[DataRequired(message='Введите логин')])
    password = PasswordField('Пароль', validators=[DataRequired(message='Введите пароль')])
    submit = SubmitField('Войти')


class CharacterForm(FlaskForm):
    name = StringField('Имя персонажа', validators=[
        DataRequired(message='Введите имя'),
        Length(max=100)
    ])
    avatar = FileField('Аватарка', validators=[
        FileAllowed(['jpg', 'jpeg', 'png', 'gif', 'webp'], 'Только изображения!')
    ])
    first_message = TextAreaField('Первое сообщение', validators=[Optional(), Length(max=5000)])
    behavior = TextAreaField('Поведение (системный промпт)', validators=[Optional(), Length(max=10000)])
    appearance = TextAreaField('Внешность', validators=[Optional(), Length(max=5000)])
    is_private = BooleanField('Приватный персонаж 👻')
    submit = SubmitField('Сохранить')


class AdminSettingsForm(FlaskForm):
    site_name = StringField('Название сайта', validators=[DataRequired(), Length(max=200)])
    lm_studio_host = StringField('LM Studio Host', validators=[DataRequired()])
    lm_studio_port = IntegerField('LM Studio Port', validators=[DataRequired(), NumberRange(min=1, max=65535)])
    rp_model = SelectField('Модель для РП', choices=[], validators=[Optional()])
    vision_model = SelectField('Vision модель', choices=[], validators=[Optional()])
    vision_enabled = BooleanField('Включить Vision (генерация внешности)')
    global_system_prompt = TextAreaField('Глобальный системный промпт', validators=[Optional()])
    default_token_limit = IntegerField('Лимит токенов/час (по умолчанию)', validators=[
        DataRequired(), NumberRange(min=1000, max=1000000)
    ])
    context_size = IntegerField('Размер контекста модели (токенов)', validators=[
        DataRequired(), NumberRange(min=1024, max=1000000)
    ])
    max_response_tokens = IntegerField('Резерв на ответ модели (токенов)', validators=[
        DataRequired(), NumberRange(min=128, max=32768)
    ])
    submit = SubmitField('Сохранить')


class BanForm(FlaskForm):
    username = StringField('Имя пользователя', validators=[Optional()])
    ip_address = StringField('IP адрес', validators=[Optional()])
    reason = StringField('Причина', validators=[Optional(), Length(max=500)])
    duration = SelectField('Длительность', choices=[
        ('10s', '10 секунд'),
        ('1m', '1 минута'),
        ('5m', '5 минут'),
        ('30m', '30 минут'),
        ('1h', '1 час'),
        ('6h', '6 часов'),
        ('12h', '12 часов'),
        ('1d', '1 день'),
        ('3d', '3 дня'),
        ('7d', '7 дней'),
        ('30d', '30 дней'),
        ('permanent', 'Навсегда ☠️')
    ])
    submit = SubmitField('Забанить')


class UserTokenLimitForm(FlaskForm):
    token_limit = IntegerField('Лимит токенов/час', validators=[
        DataRequired(), NumberRange(min=0, max=10000000)
    ])
    submit = SubmitField('Обновить')

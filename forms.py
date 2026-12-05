from flask_wtf import FlaskForm
from flask_wtf.file import FileAllowed, FileField
from wtforms import (
    BooleanField,
    DecimalField,
    IntegerField,
    PasswordField,
    SelectField,
    StringField,
    SubmitField,
    TextAreaField,
)
from wtforms.validators import DataRequired, Length, NumberRange, Optional, ValidationError

from i18n import lazy
from models import User


class RegisterForm(FlaskForm):
    # Подписи и сообщения — Lazy-строки: переводятся в момент рендера,
    # поэтому форма всегда говорит на языке текущего запроса.
    username = StringField(lazy('forms.username'), validators=[
        DataRequired(message=lazy('forms.enter_login')),
        Length(min=3, max=80, message=lazy('forms.login_length'))
    ])
    password = PasswordField(lazy('forms.password'), validators=[
        DataRequired(message=lazy('forms.enter_password')),
        Length(min=8, max=128, message=lazy('forms.password_length'))
    ])
    submit = SubmitField(lazy('auth.register.submit'))

    def validate_username(self, field):
        if User.query.filter_by(username=field.data.strip().lower()).first():
            raise ValidationError(lazy('forms.username_taken'))


class LoginForm(FlaskForm):
    username = StringField(lazy('forms.username'), validators=[DataRequired(message=lazy('forms.enter_login'))])
    password = PasswordField(lazy('forms.password'), validators=[DataRequired(message=lazy('forms.enter_password'))])
    submit = SubmitField(lazy('auth.login.submit'))


class CharacterForm(FlaskForm):
    name = StringField(lazy('forms.character_name'), validators=[
        DataRequired(message=lazy('forms.enter_name')),
        Length(max=100)
    ])
    avatar = FileField(lazy('forms.avatar'), validators=[
        FileAllowed(['jpg', 'jpeg', 'png', 'gif', 'webp'], lazy('forms.images_only'))
    ])
    first_message = TextAreaField(lazy('forms.character_first_message'), validators=[Optional(), Length(max=5000)])
    behavior = TextAreaField(lazy('forms.character_behavior'), validators=[Optional(), Length(max=10000)])
    appearance = TextAreaField(lazy('forms.character_appearance'), validators=[Optional(), Length(max=5000)])
    is_private = BooleanField(lazy('forms.character_private'))
    submit = SubmitField(lazy('forms.save'))


class AdminSettingsForm(FlaskForm):
    site_name = StringField(lazy('forms.site_name'), validators=[DataRequired(), Length(max=200)])
    lm_studio_host = StringField('LM Studio Host', validators=[DataRequired()])
    lm_studio_port = IntegerField('LM Studio Port', validators=[DataRequired(), NumberRange(min=1, max=65535)])
    rp_model = SelectField(lazy('forms.rp_model'), choices=[], validators=[Optional()])
    vision_model = SelectField(lazy('forms.vision_model'), choices=[], validators=[Optional()])
    vision_enabled = BooleanField(lazy('forms.vision_enabled'))
    global_system_prompt = TextAreaField(lazy('forms.global_prompt'), validators=[Optional()])
    default_token_limit = IntegerField(lazy('forms.default_limit'), validators=[
        Optional(), NumberRange(min=1000, max=1000000)
    ])
    context_size = IntegerField(lazy('forms.context_size'), validators=[
        DataRequired(), NumberRange(min=1024, max=1000000)
    ])
    max_response_tokens = IntegerField(lazy('forms.response_reserve'), validators=[
        DataRequired(), NumberRange(min=128, max=32768)
    ])
    # Параметры сэмплинга (план, этап 5): раньше temperature была константой.
    temperature = DecimalField(lazy('forms.temperature'), places=2, validators=[
        Optional(), NumberRange(min=0, max=2)
    ])
    top_p = DecimalField(lazy('forms.top_p'), places=2, validators=[
        Optional(), NumberRange(min=0.01, max=1)
    ])
    submit = SubmitField(lazy('forms.save'))


class BanForm(FlaskForm):
    username = StringField(lazy('forms.ban_username'), validators=[Optional()])
    ip_address = StringField(lazy('forms.ban_ip'), validators=[Optional()])
    reason = StringField(lazy('forms.ban_reason'), validators=[Optional(), Length(max=500)])
    duration = SelectField(lazy('forms.ban_duration'), choices=[
        ('10s', lazy('admin.duration_10s')),
        ('1m', lazy('admin.duration_1m')),
        ('5m', lazy('admin.duration_5m')),
        ('30m', lazy('admin.duration_30m')),
        ('1h', lazy('admin.duration_1h')),
        ('6h', lazy('admin.duration_6h')),
        ('12h', lazy('admin.duration_12h')),
        ('1d', lazy('admin.duration_1d')),
        ('3d', lazy('admin.duration_3d')),
        ('7d', lazy('admin.duration_7d')),
        ('30d', lazy('admin.duration_30d')),
        ('permanent', lazy('admin.duration_permanent'))
    ])
    submit = SubmitField(lazy('forms.ban_submit'))


class UserTokenLimitForm(FlaskForm):
    token_limit = IntegerField(lazy('forms.token_limit'), validators=[
        DataRequired(), NumberRange(min=0, max=10000000)
    ])
    submit = SubmitField(lazy('forms.update'))

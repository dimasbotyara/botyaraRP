"""Локализация интерфейса: русский и английский.

Язык определяется в таком порядке:
1. ``g.locale`` — принудительно заданный язык (фоновые задачи, тесты);
2. cookie ``lang`` — явный выбор пользователя (переключатель в настройках
   и на страницах входа);
3. ``user.language`` — сохранённая настройка аккаунта;
4. заголовок ``Accept-Language`` браузера — автоопределение при первом входе;
5. ``DEFAULT_LANGUAGE`` — русский.

Строки для JavaScript передаются клиенту словарём ``window.I18N`` целиком
(ключи плоские, ``{name}`` — плейсхолдеры); хелперы ``t``/``tn`` объявлены
в ``static/js/main.js``.
"""
from datetime import datetime

from flask import current_app, g, has_app_context, has_request_context, request
from markupsafe import escape

DEFAULT_LANGUAGE = 'ru'
LANGUAGES = ('ru', 'en')
COOKIE_NAME = 'lang'
COOKIE_MAX_AGE = 365 * 24 * 60 * 60

# Варианты для переключателя в настройках и на страницах входа.
LANGUAGE_CHOICES = [
    {'code': 'ru', 'native': 'Русский', 'flag': '🇷🇺'},
    {'code': 'en', 'native': 'English', 'flag': '🇬🇧'},
]

_DATE_FORMATS = {
    'ru': {'date': '%d.%m.%Y', 'datetime': '%d.%m.%Y %H:%M', 'short': '%d.%m %H:%M:%S'},
    'en': {'date': '%m/%d/%Y', 'datetime': '%m/%d/%Y %H:%M', 'short': '%m/%d %H:%M:%S'},
}

RU = {
    # --- Навигация ---
    'nav.aria': 'Основная навигация',
    'nav.home': 'Главная',
    'nav.leaderboard': 'Лидеры',
    'nav.settings': 'Настройки',
    'nav.admin': 'Админ-панель',
    'nav.profile': 'Мой профиль',
    'nav.logout': 'Выйти',

    # --- Общие ---
    'common.cancel': 'Отмена',
    'common.delete': 'Удалить',
    'common.save': 'Сохранить',
    'common.ok': 'ОК',
    'common.confirm': 'Подтвердить',
    'common.back': '← Назад',
    'common.close': 'Закрыть',
    'common.error': 'Ошибка',
    'common.clear': 'Очистить',

    # --- Flash-сообщения ---
    'flash.login_required': 'Пожалуйста, войдите в аккаунт',
    'flash.username_taken': 'Этот логин уже занят',
    'flash.too_many_attempts': 'Слишком много попыток входа. Повторите через {retry} сек.',
    'flash.invalid_credentials': 'Неверный логин или пароль',
    'flash.ban_need_target': 'Укажите имя пользователя или IP',
    'flash.user_not_found': 'Пользователь не найден',
    'flash.cannot_ban_self': 'Нельзя забанить самого себя',
    'flash.cannot_change_own_admin': 'Нельзя менять свои права администратора',
    'flash.admins_file_error': 'Не удалось обновить admins.txt — проверьте права на файл',
    'flash.user_banned': 'Пользователь забанен',
    'flash.ban_lifted': 'Бан снят',
    'flash.character_deleted': 'Персонаж удалён',
    'flash.settings_saved': 'Настройки сохранены',
    'flash.backup_create_error': 'Ошибка создания бэкапа: {error}',

    # --- Авторизация ---
    'auth.login.title': 'Вход',
    'auth.login.subtitle': 'Войдите в {site}',
    'auth.login.submit': 'Войти',
    'auth.login.no_account': 'Нет аккаунта?',
    'auth.login.register_link': 'Зарегистрироваться',
    'auth.register.title': 'Регистрация',
    'auth.register.subtitle': 'Создайте аккаунт для доступа к {site}',
    'auth.register.submit': 'Зарегистрироваться',
    'auth.register.have_account': 'Уже есть аккаунт?',
    'auth.register.login_link': 'Войти',
    'auth.username_placeholder': 'Введите логин',
    'auth.password_placeholder': 'Введите пароль',
    'auth.show_password': 'Показать пароль',
    'auth.hide_password': 'Скрыть пароль',
    'auth.password_hint': 'Минимум 8 символов',
    'auth.language_switch': 'Язык интерфейса',
    'auth.banned.page_title': 'Заблокирован — {site}',
    'auth.banned.title': '🚫 Вы заблокированы',
    'auth.banned.reason': 'Причина:',
    'auth.banned.remaining': 'Осталось:',
    'auth.banned.permanent': '☠️ Бан навсегда',
    'auth.banned.retry': 'Попробовать снова',

    # --- Главная ---
    'main.title': 'Персонажи',
    'main.create': 'Создать персонажа',
    'main.search_placeholder': '🔍 Поиск персонажей по имени или описанию...',
    'main.search_aria': 'Поиск персонажей',
    'main.empty': 'Персонажей пока нет 😢',
    'main.create_first': 'Создать первого!',
    'main.nothing_found': 'Ничего не найдено 🔍',
    'main.meta_chats': 'Чатов',
    'main.meta_rating': 'Рейтинг',
    'main.edit_aria': 'Редактировать персонажа',
    'main.delete_aria': 'Удалить персонажа',

    # --- Профиль ---
    'profile.admin_badge': '👑 Админ',
    'profile.joined': 'На сайте с {date}',
    'profile.stat.messages': 'Сообщений',
    'profile.stat.chats': 'Чатов',
    'profile.stat.characters': 'Персонажей',
    'profile.stat.rating': 'Рейтинг',
    'profile.characters': 'Персонажи',
    'profile.chats_count': '{n} чат|{n} чата|{n} чатов',

    # --- Таблица лидеров ---
    'leaderboard.page_title': 'Таблица лидеров — {site}',
    'leaderboard.title': '🏆 Таблица лидеров',
    'leaderboard.users': '👥 Пользователи',
    'leaderboard.characters': '🎭 Персонажи',
    'leaderboard.by_messages': 'По сообщениям',
    'leaderboard.by_chats': 'По чатам',
    'leaderboard.by_rating': 'По рейтингу',
    'leaderboard.user': 'Пользователь',
    'leaderboard.messages': 'Сообщений',
    'leaderboard.chats': 'Чатов',
    'leaderboard.registered': 'Дата регистрации',
    'leaderboard.character': 'Персонаж',
    'leaderboard.creator': 'Создатель',
    'leaderboard.rating': 'Рейтинг',
    'leaderboard.no_users': 'Пока нет пользователей',
    'leaderboard.no_characters': 'Пока нет персонажей',

    # --- Персонажи ---
    'character.page_title.create': 'Создание персонажа — {site}',
    'character.page_title.edit': 'Редактирование персонажа — {site}',
    'character.heading.create': 'Создание персонажа',
    'character.heading.edit': 'Редактирование персонажа',
    'character.avatar_alt': 'Аватар',
    'character.placeholder_hint': 'В полях можно использовать {{char}} (имя персонажа) и {{user}} (ваше имя).',
    'character.avatar_hint': 'Нажмите или перетащите',
    'character.vision_generate': '🔮 Сгенерировать внешность',
    'character.vision_need_avatar': 'Сначала загрузите аватарку',
    'character.vision_hint_ready': 'Vision модель опишет внешность по аватарке',
    'character.vision_hint_upload': 'Загрузите аватарку, чтобы сгенерировать внешность',
    'character.vision_generating': 'Генерация внешности...',
    'character.vision_progress': 'Генерация внешности... {sec}с',
    'character.vision_cancel': 'Отмена',
    'character.vision_done': 'Внешность сгенерирована',
    'character.vision_cancelled': 'Генерация отменена',
    'character.vision_save_first': ('Сначала сохраните персонажа с аватаркой, '
                                    'затем откройте редактирование и сгенерируйте внешность.'),
    'character.file_too_big': 'Файл слишком большой! Максимум 10 МБ.',
    'character.upload_image': 'Пожалуйста, загрузите изображение.',
    'character.field_name': 'Имя персонажа *',
    'character.field_name_placeholder': 'Введите имя персонажа',
    'character.field_first_message': 'Первое сообщение',
    'character.field_first_message_placeholder': ('Что персонаж скажет в начале чата '
                                                   '(оставьте пустым если не нужно)'),
    'character.field_behavior': 'Поведение (системный промпт)',
    'character.field_behavior_placeholder': ('Опишите характер, манеру речи, '
                                             'предысторию персонажа...'),
    'character.field_appearance': 'Внешность',
    'character.field_appearance_hint_vision': '(можно написать вручную или сгенерировать по аватарке)',
    'character.field_appearance_hint': '(опишите внешность персонажа вручную)',
    'character.field_appearance_placeholder': ('Опишите внешность персонажа: пол, возраст, '
                                               'волосы, глаза, одежда...'),
    'character.field_private': '👻 Приватный персонаж (виден только вам и админу)',

    # --- Чат ---
    'chat.page_title': '{name} — {site}',
    'chat.sidebar_aria': 'Чаты с персонажем',
    'chat.sidebar_toggle_aria': 'Список чатов',
    'chat.to_characters': 'К персонажам',
    'chat.new': 'Новый чат',
    'chat.search_placeholder': 'Поиск чатов...',
    'chat.search_aria': 'Поиск чатов',
    'chat.default_title': 'Чат №{id}',
    'chat.messages_count': '{n} сообщение|{n} сообщения|{n} сообщений',
    'chat.rename': 'Переименовать',
    'chat.rename_aria': 'Переименовать чат',
    'chat.delete_aria': 'Удалить чат',
    'chat.no_chats': 'Чатов пока нет',
    'chat.empty_text': 'Начните новый чат с этим персонажем',
    'chat.start': 'Начать чат',
    'chat.scroll_bottom': 'К последним сообщениям',
    'chat.down': 'Вниз',
    'chat.queue': 'Место в очереди: ...',
    'chat.queue_position': 'Место в очереди: {n}',
    'chat.input_placeholder': 'Написать сообщение...',
    'chat.input_aria': 'Текст сообщения',
    'chat.send': 'Отправить',
    'chat.send_aria': 'Отправить сообщение',
    'chat.stop': 'Остановить',
    'chat.stop_aria': 'Остановить генерацию',
    'chat.cancelled_badge': 'прервано',
    'chat.cancelled_title': 'Генерация была прервана',
    'chat.copy': 'Копировать',
    'chat.copy_aria': 'Копировать сообщение',
    'chat.edit': 'Редактировать',
    'chat.edit_aria': 'Редактировать сообщение',
    'chat.delete_msg_aria': 'Удалить сообщение',
    'chat.regenerate': 'Регенерация',
    'chat.regenerate_aria': 'Регенерировать ответ',
    'chat.like': 'Лайк',
    'chat.dislike': 'Дизлайк',
    'chat.retry': 'Повторить',
    'chat.cancelled_markdown': '**⚠️ Генерация отменена.**',
    'chat.variant_prev': 'Предыдущий вариант ответа',
    'chat.variant_next': 'Следующий вариант ответа',
    'chat.context_label': 'Контекст',
    'chat.context_title': 'Примерная оценка окна контекста, занятого историей и системным промптом',
    'chat.context_value': '≈ {used} / {total}',
    'chat.context_title_exact': 'Точные токены по данным модели: промпт {prompt} + ответ {completion}',
    'chat.context_value_exact': '{used} / {total}',
    'chat.context_full': 'история скоро начнёт вытесняться',

    # --- Карточки персонажей (экспорт/импорт) ---
    'card.import_title': 'Импорт карточки — {site}',
    'card.import_heading': 'Импорт карточки персонажа',
    'card.import_hint': 'Поддерживаются JSON-карточки Tavern V2 и PNG с метаданными chara.',
    'card.file_label': 'Файл карточки (.json или .png)',
    'card.import_submit': 'Импортировать',
    'card.import_success': 'Карточка импортирована',
    'card.export_notes': 'Экспортировано из botyaraRP',
    'card.export_json': 'Скачать JSON',

    # --- Системные промпты LLM (не показываются в интерфейсе) ---
    'prompt.user_preferences': 'Предпочтения пользователя по стилю общения: {preferences}',
    'prompt.role': 'Ты играешь роль персонажа по имени {name}.',
    'prompt.role_with_behavior': 'Ты играешь роль персонажа по имени {name}. {behavior}',
    'prompt.appearance': 'Твоя внешность: {appearance}',
    'prompt.user_name': 'Имя собеседника: {name}',
    'prompt.first_message': 'Твоё первое сообщение при начале разговора было: "{message}"',
    'prompt.reply_language': 'Всегда отвечай на том же языке, на котором к тебе обращается собеседник.',
    'prompt.title_request': (
        'Ты генератор названий. Придумай ОДНО короткое название (2-4 слова) для ролплей-чата. '
        'Отвечай ТОЛЬКО названием. Без кавычек, без пояснений, без нумерации. '
        'Язык — такой же как в диалоге.\n\n'
        'Бот сказал: {bot}\n'
        'Пользователь ответил: {user}\n\n'
        'Название:'
    ),

    # --- Настройки (оверлей) ---
    'settings.title': 'Настройки',
    'settings.close': 'Закрыть',
    'settings.language': 'Язык интерфейса',
    'settings.theme': 'Тема оформления',
    'settings.theme_dark': '🌙 Catppuccin Mocha',
    'settings.theme_light': '☀️ Catppuccin Latte',
    'settings.theme_gruvbox_dark': '🪵 Gruvbox Dark',
    'settings.theme_gruvbox_light': '📜 Gruvbox Light',
    'settings.theme_dracula': '🧛 Dracula',
    'settings.theme_nord': '❄️ Nord',
    'settings.theme_tokyo_night': '🌃 Tokyo Night',
    'settings.theme_rose_pine': '🌹 Rosé Pine',
    'settings.accent': 'Акцентный цвет',
    'settings.name_title': 'Имя для ИИ',
    'settings.name_label': 'Отображаемое имя (так ИИ будет обращаться к вам)',
    'settings.name_show': 'ИИ видит моё имя',
    'settings.name_show_hint': ('Если выключено, ИИ не будет знать ваше имя '
                                'и будет общаться обезличенно'),
    'settings.personalization_title': 'Персонализация',
    'settings.personalization_label': 'Инструкции для ИИ по стилю общения',
    'settings.personalization_placeholder': ('Например: используй эмодзи, пиши кратко, '
                                             'обращайся на ты...'),
    'settings.personalization_hint': ('Глобальный промпт и промпт персонажа имеют '
                                      'приоритет над этими настройками'),
    'settings.account_title': 'Аккаунт',
    'settings.account_login': 'Логин:',
    'settings.account_registered': 'Зарегистрирован:',
    'settings.account_token_limit': 'Лимит токенов/час:',
    'settings.account_used': '(использовано: {n})',
    'settings.account_role': 'Роль:',
    'settings.account_admin': '👑 Администратор',
    'settings.save_error': 'Не удалось сохранить настройки',

    # Данные аккаунта: экспорт и удаление (PLAN.md, пункт 4)
    'settings.data_title': 'Мои данные',
    'settings.data_hint': 'Выгрузка профиля, собственных персонажей и чатов в переносимом формате JSON с аватарами. Пароль и служебные сведения в выгрузку не входят.',
    'settings.data_export': 'Скачать мои данные (ZIP)',
    'settings.delete_title': 'Удаление аккаунта',
    'settings.delete_hint': 'Действие необратимо. Ваши чаты и сообщения будут удалены. Ваши персонажи без чужих чатов тоже удалятся. Персонажи, с которыми общаются другие пользователи, останутся у них и перейдут к служебной учётной записи, а чаты других людей сохранятся.',
    'settings.delete_username_label': 'Введите ваш логин для подтверждения',
    'settings.delete_password_label': 'Пароль',
    'settings.delete_button': 'Удалить аккаунт',
    'settings.delete_missing_fields': 'Введите логин и пароль',
    'settings.delete_confirm_title': 'Удалить аккаунт?',
    'settings.delete_confirm_message': 'Все ваши чаты и персонажи без чужих чатов будут удалены безвозвратно. Продолжить?',
    'settings.delete_confirm_button': 'Удалить навсегда',

    # --- Названия акцентных цветов ---
    'color.rosewater': 'Розовая вода',
    'color.flamingo': 'Фламинго',
    'color.pink': 'Розовый',
    'color.mauve': 'Лиловый',
    'color.red': 'Красный',
    'color.maroon': 'Бордовый',
    'color.peach': 'Персиковый',
    'color.yellow': 'Жёлтый',
    'color.green': 'Зелёный',
    'color.teal': 'Бирюзовый',
    'color.sky': 'Небесный',
    'color.sapphire': 'Сапфировый',
    'color.blue': 'Синий',
    'color.lavender': 'Лавандовый',

    # --- Админ-панель ---
    'admin.page_title': 'Админ-панель — {site}',
    'admin.heading': '👑 Админ-панель',
    'admin.stat_users': 'Пользователей',
    'admin.stat_characters': 'Персонажей',
    'admin.stat_chats': 'Чатов',
    'admin.stat_messages': 'Сообщений',
    'admin.stat_active_bans': 'Активных банов',
    'admin.management': '⚙️ Управление',
    'admin.site_settings': 'Настройки сайта',
    'admin.users_link': 'Пользователи',
    'admin.logs_link': 'Логи',
    'admin.backup_link': 'Бэкап',
    'admin.ban_title': '🚫 Забанить пользователя',
    'admin.ban_username': 'Имя пользователя',
    'admin.ban_ip': 'Или IP адрес',
    'admin.ban_ip_hint': ('Внимание: бан по IP затронет всех пользователей с этим '
                          'адресом (общий NAT/прокси).'),
    'admin.ban_reason': 'Причина',
    'admin.ban_reason_placeholder': 'Причина бана',
    'admin.ban_duration': 'Длительность',
    'admin.ban_submit': 'Забанить',
    'admin.duration_10s': '10 секунд 😂',
    'admin.duration_1m': '1 минута',
    'admin.duration_5m': '5 минут',
    'admin.duration_30m': '30 минут',
    'admin.duration_1h': '1 час',
    'admin.duration_6h': '6 часов',
    'admin.duration_12h': '12 часов',
    'admin.duration_1d': '1 день',
    'admin.duration_3d': '3 дня',
    'admin.duration_7d': '7 дней',
    'admin.duration_30d': '30 дней',
    'admin.duration_permanent': 'Навсегда ☠️',
    'admin.bans_title': '🔒 Активные баны',
    'admin.th_user': 'Пользователь',
    'admin.th_ip': 'IP',
    'admin.th_reason': 'Причина',
    'admin.th_remaining': 'Осталось',
    'admin.unban': 'Разбанить',
    'admin.no_bans': 'Нет активных банов 🎉',
    'admin.characters_title': '🎭 Персонажи',
    'admin.th_name': 'Имя',
    'admin.th_creator': 'Создатель',
    'admin.th_private': 'Приватный',
    'admin.th_chats': 'Чатов',
    'admin.th_rating': 'Рейтинг',
    'admin.th_actions': 'Действия',
    'admin.delete_character': 'Удалить',
    'admin.no_characters': 'Персонажей пока нет',

    'admin.users.page_title': 'Пользователи — {site}',
    'admin.users.heading': '👥 Пользователи',
    'admin.users.th_login': 'Логин',
    'admin.users.th_display': 'Отображаемое имя',
    'admin.users.th_ip': 'IP',
    'admin.users.th_limit': 'Лимит токенов/час',
    'admin.users.th_used': 'Использовано',
    'admin.users.th_registered': 'Дата регистрации',
    'admin.users.th_actions': 'Действия',
    'admin.users.ban': 'Бан',
    'admin.users.limit_aria': 'Лимит токенов для {user}',
    'admin.users.save_limit_aria': 'Сохранить лимит',
    'admin.users.no_users': 'Пользователей пока нет',
    'admin.users.make_admin': 'Выдать админа',
    'admin.users.revoke_admin': 'Снять админа',
    'admin.users.make_admin_aria': 'Выдать права администратора: {user}',
    'admin.users.revoke_admin_aria': 'Снять права администратора: {user}',
    'admin.users.admins_file_hint': ('👑 Администраторы управляются файлом admins.txt в корне проекта: '
                                    'впишите ники через пробел, запятую или с новой строки — изменения '
                                    'применяются на лету. Кнопки ниже тоже обновляют этот файл.'),

    'admin.settings.page_title': 'Настройки сайта — {site}',
    'admin.settings.heading': '⚙️ Настройки сайта',
    'admin.settings.general': '🌐 Общие',
    'admin.settings.site_name': 'Название сайта',
    'admin.settings.models': '🤖 LM Studio',
    'admin.settings.rp_model': 'Модель для РП',
    'admin.settings.refresh': '🔄 Обновить',
    'admin.settings.vision_model': 'Vision модель',
    'admin.settings.vision_toggle': 'Включить Vision (генерация внешности по аватарке)',
    'admin.settings.prompt_section': '📝 Системный промпт',
    'admin.settings.prompt_label': 'Глобальный системный промпт',
    'admin.settings.prompt_hint': 'Этот промпт будет применяться ко всем персонажам',
    'admin.settings.limits': '🔢 Лимиты и контекст',
    'admin.settings.default_limit': 'Лимит токенов/час по умолчанию для новых пользователей',
    'admin.settings.context_size': 'Размер контекста модели (токенов)',
    'admin.settings.context_hint': 'Контекстное окно загруженной в LM Studio модели',
    'admin.settings.response_reserve': 'Резерв на ответ модели (токенов)',
    'admin.settings.response_hint': ('Сколько токенов оставить модели на ответ; '
                                     'история обрезается с учётом резерва'),
    'admin.settings.sampling': 'Генерация',
    'admin.settings.temperature': 'Temperature',
    'admin.settings.temperature_hint': ('0 — предсказуемо и строго, 1–2 — смелее и '
                                        'разнообразнее. Для ролеплея 0.7–1.0.'),
    'admin.settings.top_p': 'Top-P',
    'admin.settings.top_p_hint': ('Ядерная выборка (0.01–1). Пусто — параметр '
                                  'не отправляется в LM Studio.'),
    'admin.settings.not_selected': '-- Не выбрана --',
    'admin.settings.unavailable': '{model} (сохранена, сейчас недоступна)',
    'admin.settings.no_models': ('Модели не найдены. Проверьте, запущен ли LM Studio '
                                 'и правильные ли Host/Port.'),
    'admin.settings.lm_unreachable': 'Не удалось подключиться к LM Studio',

    'admin.backup.page_title': 'Бэкапы — {site}',
    'admin.backup.heading': '💾 Бэкапы',
    'admin.backup.create_title': 'Создать бэкап',
    'admin.backup.create_desc': ('Будет создан ZIP-архив со всеми данными: пользователи, '
                                 'персонажи, чаты, сообщения, настройки и все аватарки.'),
    'admin.backup.download': 'Скачать бэкап',
    'admin.backup.restore_title': 'Восстановить из бэкапа',
    'admin.backup.restore_desc': 'Загрузите ранее созданный ZIP-бэкап. Данные будут объединены с текущими:',
    'admin.backup.restore_list1': 'Существующие пользователи — обновляются (пароль не меняется)',
    'admin.backup.restore_list2': 'Новые пользователи — добавляются',
    'admin.backup.restore_list3': 'Персонажи и чаты — добавляются если не существуют',
    'admin.backup.restore_list4': ('Картинки — добавляются новые, обновляются изменённые, '
                                   'существующие не трогаются'),
    'admin.backup.zip_label': 'ZIP-файл бэкапа',
    'admin.backup.restore_btn': 'Восстановить',
    'admin.backup.restoring': 'Восстановление...',
    'admin.backup.important': '⚠️ Важно',
    'admin.backup.warn1': 'Перед восстановлением рекомендуется сделать текущий бэкап',
    'admin.backup.warn2': 'Восстановление НЕ удаляет текущие данные, а объединяет',
    'admin.backup.warn3': 'После восстановления может потребоваться перезапуск сервера',
    'admin.backup.confirm': ('Вы уверены? Данные из бэкапа будут объединены с текущими. '
                             'Пароли существующих пользователей не изменятся.'),
    'admin.backup.stat_users': 'Пользователей добавлено',
    'admin.backup.stat_characters': 'Персонажей добавлено',
    'admin.backup.stat_chats': 'Чатов добавлено',
    'admin.backup.stat_messages': 'Сообщений добавлено',
    'admin.backup.stat_bans': 'Банов добавлено',
    'admin.backup.stat_images_added': 'Картинок добавлено',
    'admin.backup.stat_images_updated': 'Картинок обновлено',
    'admin.backup.stat_images_skipped': 'Картинок пропущено',
    'admin.backup.network_error': 'Ошибка сети',

    'admin.logs.page_title': 'Логи — {site}',
    'admin.logs.heading': '📋 Логи активности',
    'admin.logs.all_categories': 'Все категории',
    'admin.logs.all_levels': 'Все уровни',
    'admin.logs.search_placeholder': 'Поиск по тексту...',
    'admin.logs.search': 'Найти',
    'admin.logs.clear': 'Очистить логи',
    'admin.logs.total': 'Всего: {n} запись|Всего: {n} записи|Всего: {n} записей',
    'admin.logs.empty': 'Логов не найдено',
    'admin.logs.page_of': 'Страница {page} из {pages}',
    'admin.logs.prev': '← Назад',
    'admin.logs.next': 'Вперёд →',
    'admin.logs.clear_confirm': 'Очистить все логи?',

    # --- Баны ---
    'ban.forever': 'Навсегда',
    'ban.expired': 'Истёк',
    'ban.less_than_second': 'Меньше секунды',
    'ban.unknown': 'Неизвестно',
    'ban.days': '{n}д',
    'ban.hours': '{n}ч',
    'ban.minutes': '{n}м',
    'ban.seconds': '{n}с',

    # --- Ошибки API и сервисов ---
    'error.forbidden': 'Нет прав',
    'error.invalid_value': 'Неверное значение',
    'error.user_not_found': 'Пользователь не найден',
    'error.cannot_ban_self': 'Нельзя забанить самого себя',
    'error.no_file': 'Файл не выбран',
    'error.zip_required': 'Нужен ZIP-файл',
    'error.unknown_field': 'Неизвестное поле',
    'error.avatar_required': 'Сначала загрузите аватарку',
    'error.vision_not_configured': 'Vision модель не настроена',
    'error.avatar_not_found': 'Файл аватарки не найден',
    'error.job_not_found': 'Задача не найдена',
    'error.chat_not_found': 'Чат не найден',
    'error.character_not_found': 'Персонаж не найден',
    'error.message_not_found': 'Сообщение не найдено',
    'error.no_access_to_character': 'Нет доступа к персонажу',
    'error.empty_message': 'Пустое сообщение',
    'error.message_too_long': 'Сообщение слишком длинное',
    'error.token_limit': 'Превышен лимит токенов в час. Подождите.',
    'error.account_banned': 'Ваш аккаунт заблокирован',
    'error.account_delete_admin': 'Администратор не может удалить свой аккаунт здесь. Сначала снимите права администратора.',
    'error.account_delete_rate_limited': 'Слишком много неудачных попыток. Повторите через {retry} сек.',
    'error.account_delete_confirm_mismatch': 'Логин не совпадает с вашим аккаунтом',
    'error.account_delete_wrong_password': 'Неверный пароль',
    'error.model_not_selected': 'Модель не выбрана. Обратитесь к администратору.',
    'error.prompt_too_long': ('Системный промпт не помещается в контекст модели: '
                              'промпт ~{system} токенов, контекст {context}, '
                              'резерв ответа {reserve}. Увеличьте размер контекста '
                              'или сократите промпты в настройках.'),
    'error.prompt_build': 'Ошибка построения промпта: {error}',
    'error.generation_not_found': 'Генерация не найдена',
    'error.rate_only_bot': 'Можно оценивать только сообщения бота',
    'error.invalid_action': 'Неверное действие',
    'error.send_message_first': 'Сначала отправьте сообщение персонажу',
    'error.cannot_regenerate': 'Невозможно регенерировать это сообщение',
    'error.cannot_switch_variant': 'Можно переключать только варианты последнего ответа',
    'error.card_no_name': 'В карточке нет имени персонажа',
    'error.card_unreadable': 'Не удалось прочитать файл карточки',
    'error.card_no_metadata': 'В PNG-карточке нет метаданных персонажа',
    'error.card_bad_metadata': 'Метаданные карточки повреждены',
    'error.card_too_big': 'Файл карточки слишком большой (максимум 2 МБ)',
    'error.generation_failed': 'Ошибка генерации',
    'error.chat_title_failed': 'Ошибка генерации названия',
    'error.avatar_too_big': 'Файл слишком большой: максимум 10 МБ.',
    'error.image_resolution': 'Изображение слишком большое по разрешению.',
    'error.image_unreadable': ('Не удалось прочитать изображение. '
                               'Поддерживаются JPEG, PNG, GIF и WEBP.'),
    'error.image_format': 'Поддерживаются только изображения JPEG, PNG, GIF и WEBP.',
    'error.image_process': 'Не удалось обработать изображение. Попробуйте другой файл.',
    'error.image_save': 'Не удалось сохранить файл. Попробуйте ещё раз.',
    'error.llm_connect': ('Не удалось подключиться к LM Studio. Проверьте адрес '
                          'и запуск сервера в настройках.'),
    'error.llm_timeout': 'Превышено время ожидания ответа от LM Studio.',
    'error.llm_connection': 'Ошибка соединения с LM Studio: {error}',
    'error.llm_api': 'Ошибка API LM Studio: {status} — {body}',
    'error.vision_no_description': 'Модель не вернула описание',
    'error.vision_file_read': 'Ошибка чтения файла: {error}',
    'error.vision_api': 'Ошибка API: {status}',
    'error.vision_connect': 'Не удалось подключиться к LM Studio',
    'error.vision_timeout': 'Превышено время ожидания',
    'error.runtime': 'Ошибка: {error}',

    # --- Журнал активности (админский лог) ---
    'log.character_created': 'Создан персонаж: {name}',
    'log.character_deleted': 'Удалён персонаж: {name}',
    'log.account_deleted': 'Аккаунт пользователя удалён по его запросу',
    'log.card_exported': 'Экспортирована карточка: {name}',
    'log.card_imported': 'Импортирована карточка: {name}',
    'vision.prompt': ('Опиши внешность персонажа на этом изображении на русском языке. '
                      'Опиши подробно: пол, примерный возраст, цвет и длину волос, цвет глаз, '
                      'телосложение, одежду, особые приметы и аксессуары. '
                      'Пиши только описание внешности, без вступлений и лишних слов. '
                      "Не используй фразы вроде 'На изображении' или 'Я вижу'."),

    # --- Бэкапы (сообщения сервиса) ---
    'backup.no_json': 'Файл backup.json не найден в архиве',
    'backup.archive_limits_exceeded': 'Архив превышает допустимые ограничения или содержит некорректные файлы',
    'backup.unsupported_version': 'Неподдерживаемая версия бэкапа: {version}',
    'backup.corrupted_section': 'Повреждённый бэкап: секция {section} должна быть списком объектов',
    'backup.bad_zip': 'Архив повреждён или не является ZIP-файлом',
    'backup.json_error': 'Ошибка парсинга JSON: {error}',
    'backup.restore_error': 'Ошибка восстановления: {error}',
    'backup.images_error': 'Данные восстановлены, но картинки не извлечены: {error}',
    'backup.restored': 'Бэкап успешно восстановлен',
    'backup.skipped_invalid': '(пропущено записей с битыми ссылками: {count})',
    'backup.images_failed': '(не извлечено картинок: {count})',

    # --- Формы (WTForms) ---
    'forms.username': 'Логин',
    'forms.password': 'Пароль',
    'forms.enter_login': 'Введите логин',
    'forms.enter_password': 'Введите пароль',
    'forms.login_length': 'Логин должен быть от 3 до 80 символов',
    'forms.password_length': 'Пароль должен быть от 8 до 128 символов',
    'forms.username_taken': 'Этот логин уже занят',
    'forms.character_name': 'Имя персонажа',
    'forms.enter_name': 'Введите имя',
    'forms.avatar': 'Аватарка',
    'forms.images_only': 'Только изображения!',
    'forms.character_first_message': 'Первое сообщение',
    'forms.character_behavior': 'Поведение (системный промпт)',
    'forms.character_appearance': 'Внешность',
    'forms.character_private': 'Приватный персонаж 👻',
    'forms.save': 'Сохранить',
    'forms.site_name': 'Название сайта',
    'forms.rp_model': 'Модель для РП',
    'forms.vision_model': 'Vision модель',
    'forms.vision_enabled': 'Включить Vision (генерация внешности)',
    'forms.global_prompt': 'Глобальный системный промпт',
    'forms.default_limit': 'Лимит токенов/час (по умолчанию)',
    'forms.context_size': 'Размер контекста модели (токенов)',
    'forms.response_reserve': 'Резерв на ответ модели (токенов)',
    'forms.temperature': 'Temperature',
    'forms.top_p': 'Top-P',
    'forms.ban_username': 'Имя пользователя',
    'forms.ban_ip': 'IP адрес',
    'forms.ban_reason': 'Причина',
    'forms.ban_duration': 'Длительность',
    'forms.ban_submit': 'Забанить',
    'forms.token_limit': 'Лимит токенов/час',
    'forms.update': 'Обновить',

    # --- JavaScript ---
    'js.confirm_title': 'Подтверждение',
    'js.message_title': 'Сообщение',
    'js.cancel': 'Отмена',
    'js.ok': 'ОК',
    'js.confirm': 'Подтвердить',
    'js.save': 'Сохранить',
    'js.delete': 'Удалить',
    'js.clear': 'Очистить',
    'js.restore': 'Восстановить',
    'js.copied': 'Скопировано!',
    'js.typing': '{name} печатает...',
    'js.nothing_found': 'Ничего не найдено',
    'js.edit_message': 'Редактировать сообщение',
    'js.rename_chat': 'Название чата',
    'js.delete_message_confirm': 'Удалить сообщение?',
    'js.delete_chat_confirm': 'Удалить чат со всеми сообщениями?',
    'js.delete_character_confirm': 'Удалить персонажа "{name}"? Все чаты будут удалены!',
    'js.character_deleted': 'Персонаж "{name}" удалён',
    'js.connection_lost': 'Соединение с сервером прервано. Частичный ответ сохранён.',
    'js.error_prefix': 'Ошибка: ',
    'js.send_error': 'Ошибка отправки',
    'js.delete_error': 'Ошибка удаления',
    'js.admin_need_target': 'Укажите имя пользователя или IP',
    'js.admin_error': 'Ошибка: {error}',
    'js.admin_banned': 'Пользователь забанен',
    'js.ban_lifted': 'Бан снят',
    'js.limit_updated': 'Лимит обновлён',
    'js.unban_confirm': 'Снять бан?',
    'js.clear_logs_confirm': 'Очистить все логи?',
    'js.token_limit_saved': 'Лимит обновлён',
    'js.admin_granted': 'Права администратора выданы',
    'js.admin_revoked': 'Права администратора сняты',
    'js.confirm_grant_admin': 'Выдать {user} права администратора?',
    'js.confirm_revoke_admin': 'Снять с {user} права администратора?',
    'js.variant_switched': 'Вариант {index} из {count}',
    'js.context_full': 'Контекст почти заполнен: {used} из {total} токенов',
}

EN = {
    # --- Navigation ---
    'nav.aria': 'Main navigation',
    'nav.home': 'Home',
    'nav.leaderboard': 'Leaderboard',
    'nav.settings': 'Settings',
    'nav.admin': 'Admin panel',
    'nav.profile': 'My profile',
    'nav.logout': 'Log out',

    # --- Common ---
    'common.cancel': 'Cancel',
    'common.delete': 'Delete',
    'common.save': 'Save',
    'common.ok': 'OK',
    'common.confirm': 'Confirm',
    'common.back': '← Back',
    'common.close': 'Close',
    'common.error': 'Error',
    'common.clear': 'Clear',

    # --- Flash messages ---
    'flash.login_required': 'Please sign in to continue',
    'flash.username_taken': 'This login is already taken',
    'flash.too_many_attempts': 'Too many sign-in attempts. Try again in {retry} s.',
    'flash.invalid_credentials': 'Invalid login or password',
    'flash.ban_need_target': 'Specify a username or an IP',
    'flash.user_not_found': 'User not found',
    'flash.cannot_ban_self': 'You cannot ban yourself',
    'flash.cannot_change_own_admin': 'You cannot change your own admin rights',
    'flash.admins_file_error': 'Failed to update admins.txt — check the file permissions',
    'flash.user_banned': 'User banned',
    'flash.ban_lifted': 'Ban lifted',
    'flash.character_deleted': 'Character deleted',
    'flash.settings_saved': 'Settings saved',
    'flash.backup_create_error': 'Backup failed: {error}',

    # --- Authentication ---
    'auth.login.title': 'Sign in',
    'auth.login.subtitle': 'Sign in to {site}',
    'auth.login.submit': 'Sign in',
    'auth.login.no_account': 'No account yet?',
    'auth.login.register_link': 'Create one',
    'auth.register.title': 'Sign up',
    'auth.register.subtitle': 'Create an account to join {site}',
    'auth.register.submit': 'Sign up',
    'auth.register.have_account': 'Already have an account?',
    'auth.register.login_link': 'Sign in',
    'auth.username_placeholder': 'Enter your login',
    'auth.password_placeholder': 'Enter your password',
    'auth.show_password': 'Show password',
    'auth.hide_password': 'Hide password',
    'auth.password_hint': 'At least 8 characters',
    'auth.language_switch': 'Interface language',
    'auth.banned.page_title': 'Banned — {site}',
    'auth.banned.title': '🚫 You are banned',
    'auth.banned.reason': 'Reason:',
    'auth.banned.remaining': 'Time left:',
    'auth.banned.permanent': '☠️ Permanent ban',
    'auth.banned.retry': 'Try again',

    # --- Main page ---
    'main.title': 'Characters',
    'main.create': 'Create character',
    'main.search_placeholder': '🔍 Search characters by name or description...',
    'main.search_aria': 'Search characters',
    'main.empty': 'No characters yet 😢',
    'main.create_first': 'Create the first one!',
    'main.nothing_found': 'Nothing found 🔍',
    'main.meta_chats': 'Chats',
    'main.meta_rating': 'Rating',
    'main.edit_aria': 'Edit character',
    'main.delete_aria': 'Delete character',

    # --- Profile ---
    'profile.admin_badge': '👑 Admin',
    'profile.joined': 'Joined {date}',
    'profile.stat.messages': 'Messages',
    'profile.stat.chats': 'Chats',
    'profile.stat.characters': 'Characters',
    'profile.stat.rating': 'Rating',
    'profile.characters': 'Characters',
    'profile.chats_count': '{n} chat|{n} chats',

    # --- Leaderboard ---
    'leaderboard.page_title': 'Leaderboard — {site}',
    'leaderboard.title': '🏆 Leaderboard',
    'leaderboard.users': '👥 Users',
    'leaderboard.characters': '🎭 Characters',
    'leaderboard.by_messages': 'By messages',
    'leaderboard.by_chats': 'By chats',
    'leaderboard.by_rating': 'By rating',
    'leaderboard.user': 'User',
    'leaderboard.messages': 'Messages',
    'leaderboard.chats': 'Chats',
    'leaderboard.registered': 'Registered',
    'leaderboard.character': 'Character',
    'leaderboard.creator': 'Creator',
    'leaderboard.rating': 'Rating',
    'leaderboard.no_users': 'No users yet',
    'leaderboard.no_characters': 'No characters yet',

    # --- Characters ---
    'character.page_title.create': 'Create character — {site}',
    'character.page_title.edit': 'Edit character — {site}',
    'character.heading.create': 'Create character',
    'character.heading.edit': 'Edit character',
    'character.avatar_alt': 'Avatar',
    'character.placeholder_hint': 'You can use {{char}} (the character name) and {{user}} (your name) in the fields.',
    'character.avatar_hint': 'Click or drag & drop',
    'character.vision_generate': '🔮 Generate appearance',
    'character.vision_need_avatar': 'Upload an avatar first',
    'character.vision_hint_ready': 'The vision model will describe the appearance from the avatar',
    'character.vision_hint_upload': 'Upload an avatar to generate the appearance',
    'character.vision_generating': 'Generating appearance...',
    'character.vision_progress': 'Generating appearance... {sec}s',
    'character.vision_cancel': 'Cancel',
    'character.vision_done': 'Appearance generated',
    'character.vision_cancelled': 'Generation cancelled',
    'character.vision_save_first': ('Save the character with an avatar first, then open '
                                    'editing and generate the appearance.'),
    'character.file_too_big': 'File is too large! 10 MB max.',
    'character.upload_image': 'Please upload an image.',
    'character.field_name': 'Character name *',
    'character.field_name_placeholder': 'Enter the character name',
    'character.field_first_message': 'First message',
    'character.field_first_message_placeholder': ('What the character says at the start '
                                                   'of a chat (leave empty if not needed)'),
    'character.field_behavior': 'Behavior (system prompt)',
    'character.field_behavior_placeholder': ('Describe the personality, speech style, '
                                             'backstory...'),
    'character.field_appearance': 'Appearance',
    'character.field_appearance_hint_vision': '(write it manually or generate from the avatar)',
    'character.field_appearance_hint': "(describe the character's appearance manually)",
    'character.field_appearance_placeholder': ("Describe the character's appearance: gender, "
                                               'age, hair, eyes, clothing...'),
    'character.field_private': '👻 Private character (visible only to you and admins)',

    # --- Chat ---
    'chat.page_title': '{name} — {site}',
    'chat.sidebar_aria': 'Chats with the character',
    'chat.sidebar_toggle_aria': 'Chat list',
    'chat.to_characters': 'Back to characters',
    'chat.new': 'New chat',
    'chat.search_placeholder': 'Search chats...',
    'chat.search_aria': 'Search chats',
    'chat.default_title': 'Chat #{id}',
    'chat.messages_count': '{n} message|{n} messages',
    'chat.rename': 'Rename',
    'chat.rename_aria': 'Rename chat',
    'chat.delete_aria': 'Delete chat',
    'chat.no_chats': 'No chats yet',
    'chat.empty_text': 'Start a new chat with this character',
    'chat.start': 'Start chat',
    'chat.scroll_bottom': 'Jump to the latest messages',
    'chat.down': 'Down',
    'chat.queue': 'Queue position: ...',
    'chat.queue_position': 'Queue position: {n}',
    'chat.input_placeholder': 'Write a message...',
    'chat.input_aria': 'Message text',
    'chat.send': 'Send',
    'chat.send_aria': 'Send message',
    'chat.stop': 'Stop',
    'chat.stop_aria': 'Stop generation',
    'chat.cancelled_badge': 'interrupted',
    'chat.cancelled_title': 'Generation was interrupted',
    'chat.copy': 'Copy',
    'chat.copy_aria': 'Copy message',
    'chat.edit': 'Edit',
    'chat.edit_aria': 'Edit message',
    'chat.delete_msg_aria': 'Delete message',
    'chat.regenerate': 'Regenerate',
    'chat.regenerate_aria': 'Regenerate response',
    'chat.like': 'Like',
    'chat.dislike': 'Dislike',
    'chat.retry': 'Retry',
    'chat.cancelled_markdown': '**⚠️ Generation cancelled.**',
    'chat.variant_prev': 'Previous response variant',
    'chat.variant_next': 'Next response variant',
    'chat.context_label': 'Context',
    'chat.context_title': 'Approximate context usage for the history and system prompt',
    'chat.context_value': '≈ {used} / {total}',
    'chat.context_title_exact': 'Exact token counts reported by the model: prompt {prompt} + completion {completion}',
    'chat.context_value_exact': '{used} / {total}',
    'chat.context_full': 'the history will start to be trimmed soon',

    # --- Character cards (export/import) ---
    'card.import_title': 'Import a card — {site}',
    'card.import_heading': 'Import a character card',
    'card.import_hint': 'Tavern V2 JSON cards and PNG files with chara metadata are supported.',
    'card.file_label': 'Card file (.json or .png)',
    'card.import_submit': 'Import',
    'card.import_success': 'The card has been imported',
    'card.export_notes': 'Exported from botyaraRP',
    'card.export_json': 'Download JSON',

    # --- LLM system prompts (never shown in the UI) ---
    'prompt.user_preferences': 'The user\'s preferred communication style: {preferences}',
    'prompt.role': 'You are playing the character named {name}.',
    'prompt.role_with_behavior': 'You are playing the character named {name}. {behavior}',
    'prompt.appearance': 'Your appearance: {appearance}',
    'prompt.user_name': 'The interlocutor\'s name: {name}',
    'prompt.first_message': 'Your first message at the start of the conversation was: "{message}"',
    'prompt.reply_language': 'Always reply in the same language the interlocutor uses to you.',
    'prompt.title_request': (
        'You are a title generator. Invent ONE short title (2-4 words) for a roleplay chat. '
        'Reply with the title ONLY. No quotes, no explanations, no numbering. '
        'Use the same language as the dialogue.\n\n'
        'The bot said: {bot}\n'
        'The user replied: {user}\n\n'
        'Title:'
    ),

    # --- Settings (overlay) ---
    'settings.title': 'Settings',
    'settings.close': 'Close',
    'settings.language': 'Interface language',
    'settings.theme': 'Color theme',
    'settings.theme_dark': '🌙 Catppuccin Mocha',
    'settings.theme_light': '☀️ Catppuccin Latte',
    'settings.theme_gruvbox_dark': '🪵 Gruvbox Dark',
    'settings.theme_gruvbox_light': '📜 Gruvbox Light',
    'settings.theme_dracula': '🧛 Dracula',
    'settings.theme_nord': '❄️ Nord',
    'settings.theme_tokyo_night': '🌃 Tokyo Night',
    'settings.theme_rose_pine': '🌹 Rosé Pine',
    'settings.accent': 'Accent color',
    'settings.name_title': 'Name for the AI',
    'settings.name_label': 'Display name (how the AI addresses you)',
    'settings.name_show': 'The AI sees my name',
    'settings.name_show_hint': "When off, the AI won't know your name and will speak to you anonymously",
    'settings.personalization_title': 'Personalization',
    'settings.personalization_label': 'Instructions for the AI about the communication style',
    'settings.personalization_placeholder': 'For example: use emoji, be brief, address me informally...',
    'settings.personalization_hint': 'The global prompt and the character prompt take precedence over these settings',
    'settings.account_title': 'Account',
    'settings.account_login': 'Login:',
    'settings.account_registered': 'Registered:',
    'settings.account_token_limit': 'Tokens per hour:',
    'settings.account_used': '(used: {n})',
    'settings.account_role': 'Role:',
    'settings.account_admin': '👑 Administrator',
    'settings.save_error': 'Failed to save the settings',

    # Account data: export and deletion (PLAN.md, item 4)
    'settings.data_title': 'My data',
    'settings.data_hint': 'Export your profile, your own characters and chats as portable JSON with avatars. Password and internal metadata are not included.',
    'settings.data_export': 'Download my data (ZIP)',
    'settings.delete_title': 'Delete account',
    'settings.delete_hint': 'This cannot be undone. Your chats and messages will be deleted, and so will your characters that nobody else has chatted with. Characters that other users have chatted with stay available to them and move to a service account; other people\'s chats are kept.',
    'settings.delete_username_label': 'Type your username to confirm',
    'settings.delete_password_label': 'Password',
    'settings.delete_button': 'Delete account',
    'settings.delete_missing_fields': 'Enter your username and password',
    'settings.delete_confirm_title': 'Delete account?',
    'settings.delete_confirm_message': 'All your chats and characters that nobody else has chatted with will be deleted permanently. Continue?',
    'settings.delete_confirm_button': 'Delete forever',

    # --- Accent color names ---
    'color.rosewater': 'Rosewater',
    'color.flamingo': 'Flamingo',
    'color.pink': 'Pink',
    'color.mauve': 'Mauve',
    'color.red': 'Red',
    'color.maroon': 'Maroon',
    'color.peach': 'Peach',
    'color.yellow': 'Yellow',
    'color.green': 'Green',
    'color.teal': 'Teal',
    'color.sky': 'Sky',
    'color.sapphire': 'Sapphire',
    'color.blue': 'Blue',
    'color.lavender': 'Lavender',

    # --- Admin panel ---
    'admin.page_title': 'Admin panel — {site}',
    'admin.heading': '👑 Admin panel',
    'admin.stat_users': 'Users',
    'admin.stat_characters': 'Characters',
    'admin.stat_chats': 'Chats',
    'admin.stat_messages': 'Messages',
    'admin.stat_active_bans': 'Active bans',
    'admin.management': '⚙️ Management',
    'admin.site_settings': 'Site settings',
    'admin.users_link': 'Users',
    'admin.logs_link': 'Logs',
    'admin.backup_link': 'Backup',
    'admin.ban_title': '🚫 Ban a user',
    'admin.ban_username': 'Username',
    'admin.ban_ip': 'Or IP address',
    'admin.ban_ip_hint': ('Note: an IP ban affects every user behind that address '
                          '(shared NAT/proxy).'),
    'admin.ban_reason': 'Reason',
    'admin.ban_reason_placeholder': 'Ban reason',
    'admin.ban_duration': 'Duration',
    'admin.ban_submit': 'Ban',
    'admin.duration_10s': '10 seconds 😂',
    'admin.duration_1m': '1 minute',
    'admin.duration_5m': '5 minutes',
    'admin.duration_30m': '30 minutes',
    'admin.duration_1h': '1 hour',
    'admin.duration_6h': '6 hours',
    'admin.duration_12h': '12 hours',
    'admin.duration_1d': '1 day',
    'admin.duration_3d': '3 days',
    'admin.duration_7d': '7 days',
    'admin.duration_30d': '30 days',
    'admin.duration_permanent': 'Permanently ☠️',
    'admin.bans_title': '🔒 Active bans',
    'admin.th_user': 'User',
    'admin.th_ip': 'IP',
    'admin.th_reason': 'Reason',
    'admin.th_remaining': 'Time left',
    'admin.unban': 'Unban',
    'admin.no_bans': 'No active bans 🎉',
    'admin.characters_title': '🎭 Characters',
    'admin.th_name': 'Name',
    'admin.th_creator': 'Creator',
    'admin.th_private': 'Private',
    'admin.th_chats': 'Chats',
    'admin.th_rating': 'Rating',
    'admin.th_actions': 'Actions',
    'admin.delete_character': 'Delete',
    'admin.no_characters': 'No characters yet',

    'admin.users.page_title': 'Users — {site}',
    'admin.users.heading': '👥 Users',
    'admin.users.th_login': 'Login',
    'admin.users.th_display': 'Display name',
    'admin.users.th_ip': 'IP',
    'admin.users.th_limit': 'Token limit/hour',
    'admin.users.th_used': 'Used',
    'admin.users.th_registered': 'Registered',
    'admin.users.th_actions': 'Actions',
    'admin.users.ban': 'Ban',
    'admin.users.limit_aria': 'Token limit for {user}',
    'admin.users.save_limit_aria': 'Save limit',
    'admin.users.no_users': 'No users yet',
    'admin.users.make_admin': 'Grant admin',
    'admin.users.revoke_admin': 'Revoke admin',
    'admin.users.make_admin_aria': 'Grant admin rights: {user}',
    'admin.users.revoke_admin_aria': 'Revoke admin rights: {user}',
    'admin.users.admins_file_hint': ('👑 Admins are managed via the admins.txt file in the project root: '
                                    'list nicknames separated by spaces, commas or newlines — changes '
                                    'apply on the fly. The buttons below also update that file.'),

    'admin.settings.page_title': 'Site settings — {site}',
    'admin.settings.heading': '⚙️ Site settings',
    'admin.settings.general': '🌐 General',
    'admin.settings.site_name': 'Site name',
    'admin.settings.models': '🤖 LM Studio',
    'admin.settings.rp_model': 'Roleplay model',
    'admin.settings.refresh': '🔄 Refresh',
    'admin.settings.vision_model': 'Vision model',
    'admin.settings.vision_toggle': 'Enable Vision (appearance generation from the avatar)',
    'admin.settings.prompt_section': '📝 System prompt',
    'admin.settings.prompt_label': 'Global system prompt',
    'admin.settings.prompt_hint': 'This prompt is applied to all characters',
    'admin.settings.limits': '🔢 Limits and context',
    'admin.settings.default_limit': 'Default token limit per hour for new users',
    'admin.settings.context_size': 'Model context size (tokens)',
    'admin.settings.context_hint': 'Context window of the model loaded in LM Studio',
    'admin.settings.response_reserve': 'Response reserve (tokens)',
    'admin.settings.response_hint': 'Tokens reserved for the reply; the history is trimmed accordingly',
    'admin.settings.sampling': 'Generation',
    'admin.settings.temperature': 'Temperature',
    'admin.settings.temperature_hint': ('0 — predictable and strict, 1–2 — bolder and more '
                                        'varied. For roleplay: 0.7–1.0.'),
    'admin.settings.top_p': 'Top-P',
    'admin.settings.top_p_hint': ('Nucleus sampling (0.01–1). Empty — the parameter '
                                  'is not sent to LM Studio.'),
    'admin.settings.not_selected': '-- Not selected --',
    'admin.settings.unavailable': '{model} (saved, currently unavailable)',
    'admin.settings.no_models': 'No models found. Check that LM Studio is running and Host/Port are correct.',
    'admin.settings.lm_unreachable': 'Failed to connect to LM Studio',

    'admin.backup.page_title': 'Backups — {site}',
    'admin.backup.heading': '💾 Backups',
    'admin.backup.create_title': 'Create a backup',
    'admin.backup.create_desc': ('A ZIP archive with all data will be created: users, characters, '
                                 'chats, messages, settings and every avatar.'),
    'admin.backup.download': 'Download backup',
    'admin.backup.restore_title': 'Restore from a backup',
    'admin.backup.restore_desc': 'Upload a previously created ZIP backup. The data will be merged with the current one:',
    'admin.backup.restore_list1': 'Existing users are updated (passwords stay unchanged)',
    'admin.backup.restore_list2': 'New users are added',
    'admin.backup.restore_list3': 'Characters and chats are added if they do not exist',
    'admin.backup.restore_list4': 'Images: new ones are added, changed ones are updated, existing ones are kept',
    'admin.backup.zip_label': 'Backup ZIP file',
    'admin.backup.restore_btn': 'Restore',
    'admin.backup.restoring': 'Restoring...',
    'admin.backup.important': '⚠️ Important',
    'admin.backup.warn1': 'It is recommended to create a fresh backup before restoring',
    'admin.backup.warn2': 'Restoring does NOT delete the current data, it merges',
    'admin.backup.warn3': 'A server restart may be required after restoring',
    'admin.backup.confirm': ('Are you sure? The backup data will be merged with the current one. '
                             'Passwords of existing users will not change.'),
    'admin.backup.stat_users': 'Users added',
    'admin.backup.stat_characters': 'Characters added',
    'admin.backup.stat_chats': 'Chats added',
    'admin.backup.stat_messages': 'Messages added',
    'admin.backup.stat_bans': 'Bans added',
    'admin.backup.stat_images_added': 'Images added',
    'admin.backup.stat_images_updated': 'Images updated',
    'admin.backup.stat_images_skipped': 'Images skipped',
    'admin.backup.network_error': 'Network error',

    'admin.logs.page_title': 'Logs — {site}',
    'admin.logs.heading': '📋 Activity logs',
    'admin.logs.all_categories': 'All categories',
    'admin.logs.all_levels': 'All levels',
    'admin.logs.search_placeholder': 'Search text...',
    'admin.logs.search': 'Search',
    'admin.logs.clear': 'Clear logs',
    'admin.logs.total': 'Total: {n} record|Total: {n} records',
    'admin.logs.empty': 'No logs found',
    'admin.logs.page_of': 'Page {page} of {pages}',
    'admin.logs.prev': '← Back',
    'admin.logs.next': 'Next →',
    'admin.logs.clear_confirm': 'Clear all logs?',

    # --- Bans ---
    'ban.forever': 'Forever',
    'ban.expired': 'Expired',
    'ban.less_than_second': 'Less than a second',
    'ban.unknown': 'Unknown',
    'ban.days': '{n}d',
    'ban.hours': '{n}h',
    'ban.minutes': '{n}m',
    'ban.seconds': '{n}s',

    # --- API and service errors ---
    'error.forbidden': 'Permission denied',
    'error.invalid_value': 'Invalid value',
    'error.user_not_found': 'User not found',
    'error.cannot_ban_self': 'You cannot ban yourself',
    'error.no_file': 'No file selected',
    'error.zip_required': 'A ZIP file is required',
    'error.unknown_field': 'Unknown field',
    'error.avatar_required': 'Upload an avatar first',
    'error.vision_not_configured': 'Vision model is not configured',
    'error.avatar_not_found': 'Avatar file not found',
    'error.job_not_found': 'Job not found',
    'error.chat_not_found': 'Chat not found',
    'error.character_not_found': 'Character not found',
    'error.message_not_found': 'Message not found',
    'error.no_access_to_character': 'No access to this character',
    'error.empty_message': 'The message is empty',
    'error.message_too_long': 'The message is too long',
    'error.token_limit': 'Hourly token limit exceeded. Please wait.',
    'error.account_banned': 'Your account is banned',
    'error.account_delete_admin': 'Administrators cannot delete their own account here. Remove the admin role first.',
    'error.account_delete_rate_limited': 'Too many failed attempts. Try again in {retry} s.',
    'error.account_delete_confirm_mismatch': 'The username does not match your account',
    'error.account_delete_wrong_password': 'Wrong password',
    'error.model_not_selected': 'No model selected. Contact the administrator.',
    'error.prompt_too_long': ('The system prompt does not fit into the model context: '
                              'prompt ~{system} tokens, context {context}, response reserve '
                              '{reserve}. Increase the context size or shorten the prompts '
                              'in the settings.'),
    'error.prompt_build': 'Failed to build the prompt: {error}',
    'error.generation_not_found': 'Generation not found',
    'error.rate_only_bot': 'Only bot messages can be rated',
    'error.invalid_action': 'Invalid action',
    'error.send_message_first': 'Send a message to the character first',
    'error.cannot_regenerate': 'This message cannot be regenerated',
    'error.cannot_switch_variant': 'Only the variants of the latest reply can be switched',
    'error.card_no_name': 'The card has no character name',
    'error.card_unreadable': 'Could not read the card file',
    'error.card_no_metadata': 'The PNG card has no character metadata',
    'error.card_bad_metadata': 'The card metadata is corrupted',
    'error.card_too_big': 'The card file is too large (2 MB max)',
    'error.generation_failed': 'Generation failed',
    'error.chat_title_failed': 'Failed to generate a title',
    'error.avatar_too_big': 'File is too large: 10 MB max.',
    'error.image_resolution': 'The image resolution is too large.',
    'error.image_unreadable': 'Could not read the image. JPEG, PNG, GIF and WEBP are supported.',
    'error.image_format': 'Only JPEG, PNG, GIF and WEBP images are supported.',
    'error.image_process': 'Could not process the image. Try another file.',
    'error.image_save': 'Could not save the file. Please try again.',
    'error.llm_connect': 'Could not connect to LM Studio. Check the address and that the server is running in the settings.',
    'error.llm_timeout': 'LM Studio took too long to respond.',
    'error.llm_connection': 'LM Studio connection error: {error}',
    'error.llm_api': 'LM Studio API error: {status} — {body}',
    'error.vision_no_description': 'The model returned no description',
    'error.vision_file_read': 'Failed to read the file: {error}',
    'error.vision_api': 'API error: {status}',
    'error.vision_connect': 'Could not connect to LM Studio',
    'error.vision_timeout': 'Timed out',
    'error.runtime': 'Error: {error}',

    # --- Activity log (admin journal) ---
    'log.character_created': 'Character created: {name}',
    'log.character_deleted': 'Character deleted: {name}',
    'log.account_deleted': 'User account deleted at the user\'s request',
    'log.card_exported': 'Card exported: {name}',
    'log.card_imported': 'Card imported: {name}',
    'vision.prompt': ('Describe the appearance of the character in this image in English. '
                      'Cover in detail: gender, approximate age, hair color and length, eye color, '
                      'build, clothing, distinctive features and accessories. '
                      'Write only the appearance description, without intros or filler. '
                      "Do not use phrases like 'In the image' or 'I see'."),

    # --- Backups (service messages) ---
    'backup.no_json': 'backup.json was not found in the archive',
    'backup.archive_limits_exceeded': 'The archive exceeds allowed limits or contains invalid files',
    'backup.unsupported_version': 'Unsupported backup version: {version}',
    'backup.corrupted_section': 'Corrupted backup: section {section} must be a list of objects',
    'backup.bad_zip': 'The archive is corrupted or is not a ZIP file',
    'backup.json_error': 'JSON parsing error: {error}',
    'backup.restore_error': 'Restore error: {error}',
    'backup.images_error': 'The data was restored, but the images were not extracted: {error}',
    'backup.restored': 'The backup has been restored successfully',
    'backup.skipped_invalid': '(records with broken references skipped: {count})',
    'backup.images_failed': '(images not extracted: {count})',

    # --- Forms (WTForms) ---
    'forms.username': 'Login',
    'forms.password': 'Password',
    'forms.enter_login': 'Enter your login',
    'forms.enter_password': 'Enter your password',
    'forms.login_length': 'Login must be 3 to 80 characters long',
    'forms.password_length': 'Password must be 8 to 128 characters long',
    'forms.username_taken': 'This login is already taken',
    'forms.character_name': 'Character name',
    'forms.enter_name': 'Enter the name',
    'forms.avatar': 'Avatar',
    'forms.images_only': 'Images only!',
    'forms.character_first_message': 'First message',
    'forms.character_behavior': 'Behavior (system prompt)',
    'forms.character_appearance': 'Appearance',
    'forms.character_private': 'Private character 👻',
    'forms.save': 'Save',
    'forms.site_name': 'Site name',
    'forms.rp_model': 'Roleplay model',
    'forms.vision_model': 'Vision model',
    'forms.vision_enabled': 'Enable Vision (appearance generation)',
    'forms.global_prompt': 'Global system prompt',
    'forms.default_limit': 'Token limit per hour (default)',
    'forms.context_size': 'Model context size (tokens)',
    'forms.response_reserve': 'Response reserve (tokens)',
    'forms.temperature': 'Temperature',
    'forms.top_p': 'Top-P',
    'forms.ban_username': 'Username',
    'forms.ban_ip': 'IP address',
    'forms.ban_reason': 'Reason',
    'forms.ban_duration': 'Duration',
    'forms.ban_submit': 'Ban',
    'forms.token_limit': 'Token limit per hour',
    'forms.update': 'Update',

    # --- JavaScript ---
    'js.confirm_title': 'Confirmation',
    'js.message_title': 'Message',
    'js.cancel': 'Cancel',
    'js.ok': 'OK',
    'js.confirm': 'Confirm',
    'js.save': 'Save',
    'js.delete': 'Delete',
    'js.clear': 'Clear',
    'js.restore': 'Restore',
    'js.copied': 'Copied!',
    'js.typing': '{name} is typing...',
    'js.nothing_found': 'Nothing found',
    'js.edit_message': 'Edit message',
    'js.rename_chat': 'Chat title',
    'js.delete_message_confirm': 'Delete this message?',
    'js.delete_chat_confirm': 'Delete the chat with all messages?',
    'js.delete_character_confirm': 'Delete character "{name}"? All chats will be deleted!',
    'js.character_deleted': 'Character "{name}" deleted',
    'js.connection_lost': 'The connection to the server was lost. The partial reply has been saved.',
    'js.error_prefix': 'Error: ',
    'js.send_error': 'Failed to send',
    'js.delete_error': 'Failed to delete',
    'js.admin_need_target': 'Specify a username or an IP',
    'js.admin_error': 'Error: {error}',
    'js.admin_banned': 'User banned',
    'js.ban_lifted': 'Ban lifted',
    'js.limit_updated': 'Limit updated',
    'js.unban_confirm': 'Lift the ban?',
    'js.clear_logs_confirm': 'Clear all logs?',
    'js.token_limit_saved': 'Limit updated',
    'js.admin_granted': 'Admin rights granted',
    'js.admin_revoked': 'Admin rights revoked',
    'js.confirm_grant_admin': 'Grant admin rights to {user}?',
    'js.confirm_revoke_admin': 'Revoke admin rights from {user}?',
    'js.variant_switched': 'Variant {index} of {count}',
    'js.context_full': 'The context is almost full: {used} of {total} tokens',
}

TRANSLATIONS = {'ru': RU, 'en': EN}

class _Lazy:
    """Отложенная строка для WTForms: переводится в момент рендера.

    Позволяет объявлять подписи и сообщения валидаторов один раз, а
    показывать их на языке текущего запроса.
    """

    __slots__ = ('key', 'params')

    def __init__(self, key, **params):
        self.key = key
        self.params = params

    def __str__(self):
        return t(self.key, **self.params)

    def __repr__(self):
        return f'Lazy({self.key!r})'

    def __mod__(self, params):
        # WTForms форматирует сообщения валидаторов через ``message % dict(...)``
        # (Length, NumberRange); накапливаем параметры до момента перевода.
        merged = dict(self.params)
        if isinstance(params, dict):
            merged.update(params)
        return _Lazy(self.key, **merged)

    def __html__(self):
        return str(escape(str(self)))


def lazy(key, **params):
    """Публичный конструктор отложенной строки (аналог gettext_lazy)."""
    return _Lazy(key, **params)


def normalize_language(value):
    """Приводит код языка к поддерживаемому или возвращает None."""
    if not value:
        return None
    code = str(value).strip().lower().replace('_', '-')
    if code in LANGUAGES:
        return code
    base = code.split('-', 1)[0]
    return base if base in LANGUAGES else None


def set_locale_override(lang):
    """Принудительно задаёт язык в текущем контексте (фоновые задачи, тесты)."""
    if has_app_context():
        g.locale = normalize_language(lang)


def _from_header(header):
    """Автоопределение по Accept-Language браузера."""
    if not header:
        return None
    best = None
    best_q = -1.0
    for part in header.split(','):
        piece = part.strip().split(';')
        if not piece or not piece[0]:
            continue
        code = piece[0].strip().lower()
        quality = 1.0
        for param in piece[1:]:
            param = param.strip()
            if param.startswith('q='):
                try:
                    quality = float(param[2:])
                except ValueError:
                    quality = 0.0
        lang = normalize_language(code)
        if lang and quality > best_q:
            best, best_q = lang, quality
    return best


def get_locale():
    """Текущий язык интерфейса (см. порядок определения в шапке модуля)."""
    if not has_app_context():
        return DEFAULT_LANGUAGE

    forced = g.get('locale')
    if forced in LANGUAGES:
        return forced

    if not has_request_context():
        return _default_language()

    cookie_lang = normalize_language(request.cookies.get(COOKIE_NAME))
    if cookie_lang:
        return cookie_lang

    try:
        from flask_login import current_user
        if current_user.is_authenticated:
            user_lang = normalize_language(getattr(current_user, 'language', ''))
            if user_lang:
                return user_lang
    except Exception:
        pass

    header_lang = _from_header(request.headers.get('Accept-Language', ''))
    if header_lang:
        return header_lang

    return _default_language()


def _default_language():
    if has_app_context():
        code = normalize_language(current_app.config.get('DEFAULT_LANGUAGE'))
        if code:
            return code
    return DEFAULT_LANGUAGE


def translate(lang, key, **params):
    """Перевод на ЯВНО заданный язык, без обращения к текущему контексту.

    Нужен фоновым задачам и потокам (SSE-генерация, бэкапы), где нет
    запроса и нельзя положиться на cookie/Accept-Language.
    """
    lang = normalize_language(lang) or DEFAULT_LANGUAGE
    text = TRANSLATIONS.get(lang, {}).get(key)
    if text is None:
        text = RU.get(key)
    if text is None:
        return key
    if params:
        try:
            text = text.format(**params)
        except (KeyError, IndexError, ValueError):
            pass
    return text


def t(key, **params):
    """Перевод строки по ключу с подстановкой ``{name}``-плейсхолдеров."""
    return translate(get_locale(), key, **params)


def _plural_index(lang, n):
    n = abs(int(n))
    if lang == 'ru':
        if n % 10 == 1 and n % 100 != 11:
            return 0
        if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14):
            return 1
        return 2
    return 0 if n == 1 else 1


def tn(key, n):
    """Перевод с числом и правильной формой множественного числа.

    Строки с формами хранятся через ``|``: RU — 3 формы, EN — 2.
    """
    text = t(key)
    if '|' not in text:
        return t(key, n=n)
    forms = text.split('|')
    index = min(_plural_index(get_locale(), n), len(forms) - 1)
    try:
        return forms[index].format(n=n)
    except (KeyError, IndexError, ValueError):
        return forms[index]


def js_translations():
    """Словарь текущего языка для клиентского ``window.I18N``.

    Ключи ``prompt.*`` — серверные шаблоны системных промптов LLM:
    они не нужны в браузере и не передаются.
    """
    lang = get_locale()
    merged = dict(RU)
    merged.update(TRANSLATIONS.get(lang, {}))
    return {k: v for k, v in merged.items() if not k.startswith('prompt.')}


def set_language_cookie(response, lang):
    """Ставит cookie выбранного языка (год), не трогая остальные настройки."""
    code = normalize_language(lang)
    if not code:
        return response
    response.set_cookie(
        COOKIE_NAME, code,
        max_age=COOKIE_MAX_AGE,
        samesite='Lax',
        httponly=False,  # код языка не секрет; пусть видят и скрипты
        path='/',
    )
    return response


def _strftime(value, kind):
    if not value:
        return ''
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError:
            return value
    fmt = _DATE_FORMATS.get(get_locale(), _DATE_FORMATS[DEFAULT_LANGUAGE])[kind]
    return value.strftime(fmt)


def format_date(value):
    """Дата в формате текущего языка (01.02.2026 / 02/01/2026)."""
    return _strftime(value, 'date')


def format_datetime(value):
    """Дата и время в формате текущего языка."""
    return _strftime(value, 'datetime')


def format_short_datetime(value):
    """Короткие дата и время (для таблиц логов)."""
    return _strftime(value, 'short')


def init_app(app):
    """Регистрирует хелперы в Jinja и контекстный процессор языка."""
    app.jinja_env.globals.update(
        t=t,
        tn=tn,
        js_translations=js_translations,
        format_date=format_date,
        format_datetime=format_datetime,
        format_short_datetime=format_short_datetime,
    )

    @app.context_processor
    def inject_i18n():
        return {
            'locale': get_locale(),
            'language_choices': LANGUAGE_CHOICES,
            'available_languages': LANGUAGES,
        }

# 🗺️ План улучшений `botyaraRP`

Дорожная карта доработок по итогам ревью кодовой базы. Задачи разбиты на логические этапы по приоритету.

**Статус: все пять этапов выполнены.** Детали и затрагиваемые файлы — в чек-листах ниже; регрессионные тесты этапов 2–5 — в `tests/test_stage5.py`.

---

## 🎨 Этап 1. Внешний вид и архитектура тем — выполнено

Цель — отвязать стили компонентов от жёсткой палитры Catppuccin и превратить систему оформления в полноценный мульти-темный движок.

- [x] **Расширить поле `User.theme` в БД** (`models.py`, миграция Alembic): увеличить длину колонки с `VARCHAR(10)` до `VARCHAR(40)`, чтобы помещались идентификаторы новых тем (`gruvbox-dark`, `gruvbox-light`, `tokyo-night`, `rose-pine` и т.д.).
- [x] **Единый реестр тем и акцентов** (`routes/settings.py`, `app.py`): вынести список поддерживаемых тем (`THEMES`, `ALLOWED_THEME_IDS`, `resolve_theme`) с сохранением полной обратной совместимости для `dark` (Catppuccin Mocha) и `light` (Catppuccin Latte).
- [x] **Семантические CSS-токены вместо прямых `--ctp-*`** (`static/css/*.css`, `templates/admin/*.html`):
  - ввести `--status-success`, `--status-danger`, `--status-warning`, `--status-info` (+ `*-rgb`), `--on-accent`, `--backdrop-open-bg`;
  - перевести акценты на `--accent-<id>` / `--accent-<id>-rgb` (оставив `--ctp-*` алиасами для обратной совместимости);
  - заменить все прямые ссылки на `--ctp-red`, `--ctp-green`, `--ctp-yellow`, `--ctp-blue` в компонентах и админских шаблонах на семантические переменные.
- [x] **Динамический `--hover-bg` от текущего акцента** (`static/css/tokens.css`): заменить захардкоженный фиолетовый `rgba(203, 166, 247, 0.08)` на `rgba(var(--accent-rgb), 0.08)`, чтобы ховеры кнопок, карточек и меню подстраивались под выбранный цвет.
- [x] **Автоматический `<meta name="theme-color">`** (`templates/base.html`, `static/js/main.js`): брать цвет шторки мобильного браузера из актуальной темы / CSS-переменной `--bg-mantle` вместо захардкоженных `#181825` и `#e6e9ef`.
- [x] **Добавить набор новых тем оформления** (`static/css/tokens.css`, `templates/settings/panel.html`, `static/css/settings.css`, `i18n.py`):
  - 🌙 **Catppuccin Mocha** (`dark`)
  - ☀️ **Catppuccin Latte** (`light`)
  - 🪵 **Gruvbox Dark** (`gruvbox-dark`)
  - 📜 **Gruvbox Light** (`gruvbox-light`)
  - 🧛 **Dracula** (`dracula`)
  - ❄️ **Nord** (`nord`)
  - 🌃 **Tokyo Night** (`tokyo-night`)
  - 🌹 **Rosé Pine** (`rose-pine`)
  - плюс карточки предпросмотра с мини-палитрой в оверлее настроек и тесты переключения/миграции.

---

## 🐛 Этап 2. Точечные баги, логика и локализация (i18n) — выполнено

- [x] **Локализация системного промпта и генератора названий чатов** (`services/llm_service.py:78–99, 285–297`): сейчас склейки в `build_messages()` (*«Ты играешь роль персонажа…»*, *«Твоя внешность…»*, *«Имя собеседника…»*) и промпт в `generate_chat_title()` написаны только на русском, что сбивает небольшие модели при общении на английском. Вынести шаблоны в `i18n.py` или выбирать язык по локали пользователя.
- [x] **Сохранение `User.language` в бэкапах и перевод сообщений `restore_backup`** (`services/backup_service.py:166–169, 190, 323`): добавить поле `language` в `export_users()` / `restore_users()` и перевести русские суффиксы про пропущенные записи/картинки на `i18n.t()`.
- [x] **Отвязать проверку дефолтного названия чата от текста перевода** (`routes/chat.py:381`): заменить `chat_title.startswith(('Чат №', 'Chat #'))` на проверку против всех локалей `LANGUAGES` (или хранение пустого `title = ''` до первой автогенерации).
- [x] **Кнопка «Перегенерировать» только на последнем ответе бота** (`templates/chat/chat.html:89`, `static/css/chat.css`): сейчас иконка регенерации видна у каждого сообщения ассистента во всей истории, хотя эндпоинт `/chat/regenerate/<chat_id>` перегенерирует только самый последний ответ (и не должен показываться у одиночного приветствия без реплик игрока).
- [x] **Экранирование спецсимволов `%` и `_` в `ILIKE`-поиске** (`routes/main.py:25`, `routes/chat.py:559`, `routes/admin.py:312`): добавить общий helper `escape_like(term)` с `escape='\\'`, чтобы поиск по `_` или `%` искал буквальные символы, а не работал как SQL-джокер.
- [x] **Уйти от устаревшего `datetime.utcnow()`** (`models.py`, `routes/*.py`, `services/*.py`, `pyproject.toml`): заменить на единый helper UTC-времени, совместимый с Python 3.12+ без `DeprecationWarning`.

---

## ⚡ Этап 3. База данных и производительность (SQLite, индексы, N+1) — выполнено

- [x] **Настроить PRAGMA для основной SQLite-базы** (`app.py`): повесить хук `event.listens_for(Engine, 'connect')` с `PRAGMA journal_mode=WAL`, `PRAGMA synchronous=NORMAL`, `PRAGMA busy_timeout=15000` и `PRAGMA foreign_keys=ON` (сейчас WAL включён только для `queue.db`, а основная `app.db` под нагрузкой потоков `waitress` может ловить `database is locked`).
- [x] **Добавить недостающие индексы БД** (`models.py` + миграция Alembic):
  - `messages(chat_id, created_at)`
  - `chats(user_id, character_id, updated_at)`
  - `characters(creator_id, is_private, created_at)`
  - `bans(user_id)` и `bans(banned_ip)`
  - `activity_logs(created_at)` и `activity_logs(category, level)`
- [x] **Убрать оставшиеся N+1 запросы**:
  - в сайдбаре чата (`templates/chat/chat.html:35`) и в поиске чатов (`routes/chat.py:568`) заменить поштучный вызов `chat.message_count` на групповой `COUNT(Message.id) ... GROUP BY chat_id`;
  - на главной (`routes/main.py`) и в лидерборде (`routes/leaderboard.py`) подгружать авторов персонажей через `joinedload(Character.creator)`.

---

## 🧱 Этап 4. Фронтенд и статика — выполнено

- [x] **Вынести inline-скрипт чата в `static/js/chat.js`** (`templates/chat/chat.html` сейчас ~40 КБ / 750 строк): передавать параметры (`character_id`, `active_chat_id`, `character_name`, `avatar`) через `data-*` атрибуты контейнера `.chat-layout`. Это позволит браузеру кэшировать JS между чатами и откроет путь к строгому `Content-Security-Policy` без `'unsafe-inline'`.
- [x] **Версионирование статики (cache-busting)** (`app.py` / `templates/base.html`): автоматически добавлять короткий хеш/mtime к URL файлов из `static/`, чтобы при обновлении CSS и JS браузеры пользователей сразу подхватывали свежие стили без `Ctrl+F5`.

---

## 🎭 Этап 5. Развитие ролеплей-функционала — выполнено

- [x] **Свайпы вариантов ответа (`◀ 1/3 ▶`)**: при регенерации не удалять предыдущий ответ модели навсегда, а сохранять альтернативные варианты и позволять переключаться между ними.
- [x] **Поддержка плейсхолдеров `{{char}}` и `{{user}}`**: подставлять имя персонажа и отображаемое имя игрока в `first_message`, `behavior` и системном промпте + добавить экспорт/импорт карточек персонажей (JSON / Tavern PNG).
- [x] **Настройки генерации (Temperature / Top-P)**: вынести параметры сэмплинга из константы в `services/llm_service.py` в настройки админки и/или индивидуальные настройки персонажа/чата.
- [x] **Индикатор заполнения контекста в чате**: показывать компактный счётчик `использовано / context_size` токенов, чтобы игрок видел, когда ранние сообщения начнут вытесняться из памяти модели.

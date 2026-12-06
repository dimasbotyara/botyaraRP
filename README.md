![botyaraRP — your stories and characters](docs/banners/banner-en.svg)

**🇬🇧 English** · [🇷🇺 Русский](README.ru.md)

# 🎭 botyaraRP

[![Tests](https://github.com/dimasbotyara/botyaraRP/actions/workflows/tests.yml/badge.svg)](https://github.com/dimasbotyara/botyaraRP/actions/workflows/tests.yml) ![Python](https://img.shields.io/badge/python-3.12-3776AB?logo=python&logoColor=white) ![Flask](https://img.shields.io/badge/flask-3.1-000000?logo=flask&logoColor=white) ![SQLite](https://img.shields.io/badge/sqlite-3-003B57?logo=sqlite&logoColor=white) ![Playwright](https://img.shields.io/badge/e2e-playwright-2EAD33?logo=playwright&logoColor=white) ![Themes](https://img.shields.io/badge/themes-8-cba6f7) ![i18n](https://img.shields.io/badge/i18n-ru%20%7C%20en-89b4fa)

A web app for roleplaying with AI characters through a local LM Studio API. Create characters, run multiple chats, customize the interface, rate messages, and manage site settings.

> 🌍 The interface is available in **Russian** and **English** with automatic detection from the browser locale. You can switch the language at any time in the settings overlay.

## ✨ Features

- 🎭 **Characters** — avatars, first message, behavior prompt, appearance, private characters
- 💬 **Chats** — streaming replies, generation queue, stop & regenerate, response variants (`◀ 1/3 ▶`), context-usage meter (exact model token counts after a completed generation, `≈` estimate otherwise), message editing
- 🎴 **Character cards** — export to Tavern V2 JSON/PNG and import cards from other apps; `{{char}}`/`{{user}}` placeholders in prompts and greetings`
- 👍 **Ratings** — likes and dislikes with a characters leaderboard
- 🎨 **Customization** — 8 color themes (Catppuccin Mocha/Latte, Gruvbox Dark/Light, Dracula, Nord, Tokyo Night, Rosé Pine) and 14 adaptive accent colors
- 🌐 **Localization** — RU/EN with browser-locale auto-detection
- 🪟 **Settings overlay** — the panel opens over the current screen; the background is blurred, click outside or press Esc to close
- 🎛️ **Generation settings** — Temperature and Top-P adjustable in the admin panel
- 👑 **Admin panel** — users, bans, logs, backups, model settings
- 🔐 **Security** — CSRF everywhere, login rate limits, POST-only logout, IP/account bans
- 📦 **Your data** — download your profile, characters and chats as a ZIP, or delete your account (see below)

Accessibility checks and their scope: [docs/ACCESSIBILITY.md](docs/ACCESSIBILITY.md).

Dependency updates, scheduled security audits and response targets are described in [docs/DEPENDENCIES.md](docs/DEPENDENCIES.md).

## 🌐 Interface language

The language is resolved in this order:

1. the `lang` cookie (explicit choice, also set by the switch on the sign-in pages);
2. the account setting saved from the settings overlay;
3. the browser's `Accept-Language` header — auto-detection;
4. `DEFAULT_LANGUAGE` (Russian) as a fallback.

The detected language is deliberately **not** written to a cookie: until the user picks a language explicitly, changing the browser locale changes the interface too.

Switch the language in the settings overlay (**⚙️ → Interface language**) or with the `?lang=en` / `?lang=ru` links on the sign-in page. Server-side messages (validation errors, flash messages, API errors) and JavaScript dialogs follow the same language. The dictionaries live in `translations/ru.py` and `translations/en.py` (RU/EN keys are identical — a test enforces this); client-side strings arrive as `window.I18N` and are rendered by `t`/`tn` from `static/js/main.js`.

Want another language? Add a dictionary under `translations/`, import and register it in `i18n.py` (`TRANSLATIONS`, `LANGUAGES` and `LANGUAGE_CHOICES`) — the rest (cookie, switch UI, admin labels, form labels) works automatically.

Chat code is split by responsibility: `routes/chat.py` handles HTTP/SSE, while `services/chat_access.py`, `services/chat_history.py` and `services/chat_generation.py` handle access, history and model streaming. In the browser, `chat-api.js`, `chat-render.js` and `chat-generation.js` load before `chat.js`, which coordinates page actions.

## 🪟 Settings overlay

Settings are **not a separate page**: the panel lives in `base.html` and opens over the current screen from the ⚙️ button in the navigation. While it is open, the rest of the interface is blurred (`.settings-backdrop` with `backdrop-filter`); clicking outside the panel, pressing Esc, or the ✕ button closes it. A direct visit to `/settings/` opens the same overlay on top of the main page, so the blurred background is always a real screen of the app.

## 📦 Your data: export and deletion

Both actions are in the settings panel, section **My data**.

- **Download (ZIP)** — `account.json` with your profile, your characters (with their avatars in `avatars/`) and your chats with messages and response variants. Password hashes, the last IP, admin rights, token counters, and other users' messages or private cards are **not** included. A chat with someone else's character contains the character's name and the author's login only.
- **Delete account** — requires your password and your username typed in as confirmation. It cannot be undone:
  - your chats and messages are deleted;
  - your characters that nobody else has chatted with are deleted together with their avatars;
  - your characters that other users have chatted with are **kept** and transferred to a service account (`deleted-xxxxxxxx`, no login possible). Those other users' chats are preserved; a private character stays private, so only admins can see it;
  - administrators cannot delete their own account here — remove the admin role first (`admins.txt` or `flask revoke-admin`);
  - activity-log entries stay for security, but are detached from the deleted account (`user_id` is cleared).

## 🖼️ Screenshots

Captured with Playwright and Chromium on an isolated test instance with demo characters and seeded messages. Model generation was stubbed; these screenshots do not demonstrate a real model connection.

| Characters | Chat |
| --- | --- |
| ![Character list](docs/screenshots/characters.png) | ![Chat](docs/screenshots/chat.png) |

| Sign in | Mobile chat |
| --- | --- |
| ![Sign in](docs/screenshots/login.png) | ![Mobile chat](docs/screenshots/chat-mobile.png) |

## 🚀 Local setup

1. Install Python 3.12 and [LM Studio](https://lmstudio.ai/). Download a model and start LM Studio's OpenAI-compatible API server.
2. Create a virtual environment and install dependencies:

   ```bash
   python -m venv .venv
   source .venv/bin/activate  # Windows: .venv\Scripts\activate
   pip install -r requirements.txt
   ```

3. `.env` is created **automatically** on first launch: the app copies `.env.example` and generates a random `SECRET_KEY` itself (the file gets `0600` permissions). No manual copying needed — sessions survive restarts out of the box.

   If `.env` already exists but `SECRET_KEY` is empty, a key is appended automatically. You can set your own key at any time; the `SECRET_KEY` environment variable takes precedence over the file.
4. Start the app:

   ```bash
   python serve.py   # production: waitress, one process, no debug
   # or
   python app.py     # development entry point (debug only with FLASK_DEBUG=1)
   ```

   On Windows, use `start.bat`; on Linux/macOS, use `./start.sh`. They create `.venv`, install only missing or mismatched requirements, and start Waitress. Startup output is colored when the terminal supports it. Python 3.12+ is required; the first setup needs internet access to download packages.
5. Update the project with `check-updates.bat` or `./check-updates.sh`. If `.git` exists, Dulwich (Git implemented in Python) performs a safe fast-forward pull only when the working tree is clean and the current branch matches its upstream. If the project came from a GitHub ZIP without `.git`, the script downloads and applies the latest GitHub archive instead. The first ZIP update asks for confirmation because the ZIP's original revision is unknown and local code edits may be overwritten. It preserves `.env`, `.venv`, `instance/`, `admins.txt`, and uploaded avatars; after that first update, it detects and refuses to overwrite local code edits. If `requirements.txt` changes, dependencies are reinstalled; restart the app after updating. To pull manually from Python in a Git checkout:

   ```bash
   python -c "from dulwich import porcelain; porcelain.pull('.')"
   ```

   Dulwich does not require the Git CLI, but remote updates require internet access. Back up `instance/` before updating.

   By default the app listens on `127.0.0.1:5100`. `HOST`, `PORT`, `THREADS` and other options are documented in `.env.example`.
6. Open `http://127.0.0.1:5100`, register, then grant yourself admin rights by adding your nickname to `admins.txt` in the project root (see below) or from the server console:

   ```bash
   flask --app app make-admin <your-username>
   ```

   Configure the LM Studio address, model, context size and response reserve in the admin panel. The default server-side address is `127.0.0.1:1234`.

### 🔁 Start the app automatically at login

The launch scripts keep the server in the foreground. Configure autostart for your own account; OS administrator privileges are not needed. Run the app once manually with `start.sh` or `start.bat` first. LM Studio is a separate service—configure it to start automatically too if the chat needs a local model. By default the website listens only on this computer (`127.0.0.1`).

#### Linux (systemd user service)

1. Get the absolute project path by running `pwd` in the project root.
2. Create `~/.config/systemd/user/botyaraRP.service`, replacing `/home/USER/PATH/botyaraRP` with that path:

   ```ini
   [Unit]
   Description=botyaraRP web app
   After=network.target

   [Service]
   Type=simple
   WorkingDirectory=/home/USER/PATH/botyaraRP
   ExecStart=/home/USER/PATH/botyaraRP/.venv/bin/python /home/USER/PATH/botyaraRP/serve.py
   Restart=on-failure
   RestartSec=5

   [Install]
   WantedBy=default.target
   ```

3. Enable it: `systemctl --user daemon-reload` then `systemctl --user enable --now botyaraRP.service`. Check with `systemctl --user status botyaraRP`; follow logs with `journalctl --user -u botyaraRP -f`.
4. To keep it running after logout, enable lingering with `loginctl enable-linger "$USER"` (availability depends on the distribution).

#### macOS (LaunchAgent)

Create `~/Library/LaunchAgents/com.botyararp.server.plist`, replacing both absolute paths below with the actual project path (plist files do not expand `$HOME`):

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>com.botyararp.server</string>
  <key>ProgramArguments</key><array>
    <string>/absolute/path/botyaraRP/.venv/bin/python</string>
    <string>/absolute/path/botyaraRP/serve.py</string>
  </array>
  <key>WorkingDirectory</key><string>/absolute/path/botyaraRP</string>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>/tmp/botyaraRP.out.log</string>
  <key>StandardErrorPath</key><string>/tmp/botyaraRP.err.log</string>
</dict></plist>
```

Load it with `launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.botyararp.server.plist`. Stop and unload it with `launchctl bootout gui/$(id -u) ~/Library/LaunchAgents/com.botyararp.server.plist`.

#### Windows 10/11 (Task Scheduler)

1. Open **Task Scheduler** → **Create Basic Task**, and choose **When I log on**.
2. Choose **Start a program**. Set **Program/script** to the full path of `start.bat`, and **Start in** to the absolute project directory.
3. Run it as your own account. To stop the app, close its console window or end it in Task Manager.

If startup fails, first verify manual startup, the project and `.venv` paths, and the port in `.env`. Do not expose the site to the public internet by changing `HOST` unless TLS, authentication, and network restrictions are configured.

### 👑 Admins: the admins.txt file

Admin rights are managed via `admins.txt` in the project root (override the path with the `ADMINS_FILE` variable). There is no auto-admin by username: registration alone never grants rights.

- The file is created on first launch; existing admins from the database are added to it automatically.
- Nicknames can be separated by **spaces, newlines, commas or semicolons** — mix them freely: `alice, bob  carol; dave`. Case does not matter; anything after `#` is a comment.
- Changes apply **in real time**: a background thread checks the file every second, plus a sync on every request. No restart needed.
- A nickname of a not-yet-registered user is kept — rights are granted right at registration.
- Granting/revoking rights **via the admin panel** (👑 buttons on the users page) and the `flask make-admin` / `flask revoke-admin` CLI commands also update the file, preserving comments.
- The file is the source of truth: deleting it recreates it from the current database admins; to revoke everyone, clear its contents instead. Restoring a backup does not change the admin list — the file is applied on top.
- You cannot change your own rights via the panel (protects against accidental self-demotion); use the file or the CLI.

`admins.txt` is not tracked by Git (just like `.env`).

The SQLite database is created at `instance/app.db` and uploaded avatars are stored outside the public static directory in `instance/uploads/`; these files are not tracked by Git. Existing files in `static/uploads/` are moved there automatically on startup so private-character avatars can be access-checked.

### 🗂️ Database migrations (Alembic)

The schema is managed by [Flask-Migrate](https://flask-migrate.readthedocs.io/) (audit item 47). On startup the app applies migrations to a fresh database; a legacy database created before migrations gets missing columns added and is stamped with the current revision — data is preserved.

```bash
flask --app app db upgrade            # apply migrations manually
flask --app app db migrate -m "..."   # generate a migration after model changes
flask --app app db current            # current database revision
```

Revisions live in `migrations/versions/`; batch mode (`render_as_batch`) is enabled for SQLite.

### 🎨 CSS structure

Styles are split by component (audit item 51): `static/css/tokens.css` (palette and themes), `base.css`, `buttons.css`, `forms.css`, `characters.css`, `chat.css`, `chat-input.css`, `settings.css`, `leaderboard.css`, `admin.css`, `logs.css`, `profile.css`, `toast.css`, `typing.css`, `components.css`, `responsive.css`. The include order in `templates/base.html` reproduces the old monolith's cascade — effective styles are unchanged. The settings overlay styles (`.settings-overlay`, `.settings-backdrop`, `.settings-panel`) live in `settings.css`.

### 🛠️ Deployment notes

- **Prefer a single process.** The generation queue is shared across processes via `instance/queue.db` (SQLite, audit item 21), so concurrency and cancellation work between workers on the same machine. The login rate limiter and background vision jobs still live in process memory, so scaling with `THREADS` is preferred over more workers.
- `/healthz` returns `{"status": "ok"}` as a process liveness check; it does not probe dependencies.
- `/readyz` checks the primary database and generation queue, reports component states, and returns HTTP 503 on failure. Probe LM Studio by setting `READINESS_CHECK_LM_STUDIO=true`; the probe uses the short `READINESS_LM_TIMEOUT` (1 second by default).
- Queue occupancy and SQLite contention diagnostics are described in [docs/OPERATIONS.md](docs/OPERATIONS.md); they do not expose chat contents. For an isolated synthetic queue load check, run `python -m tools.queue_load` (no production database or model is used).
- Generation diagnostics include an opaque `task_ref`, queue wait and total duration, outcome, and error type—never prompt, conversation, or user-setting content.
- All state-changing requests (including JSON/fetch) require a CSRF token; the frontend sends it automatically via the `X-CSRFToken` header.
- **IP bans affect everyone behind that IP** (shared NAT/proxy). Prefer username bans when possible. Banned users cannot create or modify characters, chats and messages.
- Passwords must be at least 8 characters; login attempts are rate-limited per IP+username; logout is POST-only.
- Backups merge by natural keys (username, creator+name, …), never overwrite existing passwords, skip records with broken references, and commit database changes atomically. Restore uploads are limited by `MAX_CONTENT_LENGTH_MB`; archive preflight also caps the ZIP at 272 MiB, 20,000 entries, 64 MiB of JSON, and 256 MiB expanded data. Each avatar is limited to 10 MiB and 20 megapixels, and suspicious compression ratios are rejected.
- Vision appearance descriptions run as background jobs with progress and cancellation (audit item 50): the page is not blocked and repeated clicks do not spawn duplicate jobs.

## ✅ Tests

Run backend regression tests with `python -m unittest discover -s tests -v`. They use temporary databases and a stubbed model, not a real LM Studio server. The markdown renderer's XSS tests run on Node (`node tests/test_markdown.js`) and are also invoked by the unittest suite when Node is available.

CI reports backend line coverage and enforces an 85% line-coverage floor separately for `services/chat_access.py`, `services/chat_history.py`, `services/account_service.py` and `services/queue_service.py`. This is a baseline for critical access, history, account data and queue code, not a substitute for security or integration tests. To reproduce it locally, install `coverage==7.10.7`, then run `python -m coverage run -m unittest discover -s tests -v` and `python -m coverage report -m`. To check one floor locally, run `python -m coverage report -m --include=services/chat_access.py --fail-under=85`. Coverage measures the main Python test process, not subprocesses, JavaScript or E2E coverage.

`tests/test_i18n.py` covers locale resolution (cookie → account → `Accept-Language`), RU/EN dictionary parity, plural forms and the settings overlay markup. `tests/test_stage5.py` covers the roadmap stages 2–5: localized system prompts, SQLite PRAGMAs and indexes, grouped counters, response variants, the context meter (exact vs estimated token counts), sampling settings, `{{char}}`/`{{user}}` placeholders, character-card import/export, static-asset cache-busting and extended backups.

For a manual end-to-end check without a real model, start the stub `python tests/fake_lm_studio.py 12345` and point the admin settings at `127.0.0.1:12345`.

### 🎭 E2E and visual regression (Playwright)

```bash
npm ci
npx playwright install chromium   # browsers are only needed for e2e
npm run e2e                       # the app is started automatically (seed data + LM Studio stub)
```

Specs live in `tests/e2e/specs/` (login, main page, public/private avatar access, chat with streaming, cancellation, variants and the context meter, character cards, settings overlay and themes, RU/EN switching, admin) and run in two projects: desktop and mobile. Screenshots are compared against committed baselines (`toHaveScreenshot`); while a baseline is missing the test attaches the screenshot to the report instead of failing. Create baselines with `npm run e2e:update` and commit them. CI (`Tests / e2e`) installs browsers automatically and uploads the report as an artifact.

## Local assets

Interface scripts, styles and SVG icons are served from `static/`, not a CDN. Inter Variable, Manrope Variable, Lora Variable and JetBrains Mono Variable fonts (including Cyrillic) and their licenses are in `static/fonts/`. Server-side Python dependencies and the LM Studio model must be obtained separately; chat requires a running model server.

An existing database keeps its configured site name; change it in the admin settings if needed.

## 🖌️ Icons

The interface icons that previously used Nerd Font now use a local SVG sprite from [Lucide](https://lucide.dev/). License: [static/ICON-LICENSE.txt](static/ICON-LICENSE.txt). Decorative emoji remain in the interface.

---

<div align="center">

🎭 **Create characters · Tell stories · Have fun** 💜

</div>

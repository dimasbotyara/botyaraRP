![AI Roleplay — your stories and characters](docs/banners/banner-en.svg)

**English** · [Русский](README.ru.md)

# AI Roleplay

A web app for roleplaying with AI characters through a local LM Studio API. Create characters, run multiple chats, customize the interface, rate messages, and manage site settings.

## Screenshots

Captured with Playwright and Chromium on an isolated test instance with demo characters and seeded messages. Model generation was stubbed; these screenshots do not demonstrate a real model connection.

| Characters | Chat |
| --- | --- |
| ![Character list](docs/screenshots/characters.png) | ![Chat](docs/screenshots/chat.png) |

| Sign in | Mobile chat |
| --- | --- |
| ![Sign in](docs/screenshots/login.png) | ![Mobile chat](docs/screenshots/chat-mobile.png) |

## Local setup

1. Install Python 3.12 and [LM Studio](https://lmstudio.ai/). Download a model and start LM Studio's OpenAI-compatible API server.
2. Create a virtual environment and install dependencies:

   ```bash
   python -m venv .venv
   source .venv/bin/activate  # Windows: .venv\Scripts\activate
   pip install -r requirements.txt
   ```

3. Copy `.env.example` to `.env` and set `SECRET_KEY` to a random value:

   ```bash
   cp .env.example .env
   python -c "import secrets; print(secrets.token_hex(32))"  # paste into SECRET_KEY
   ```

   Without `SECRET_KEY` the app generates a temporary random key at startup and sessions reset on every restart. There is no hardcoded fallback secret.
4. Start the app:

   ```bash
   python serve.py   # production: waitress, one process, no debug
   # or
   python app.py     # development entry point (debug only with FLASK_DEBUG=1)
   ```

   By default the app listens on `127.0.0.1:5100`. `HOST`, `PORT`, `THREADS` and other options are documented in `.env.example`.
5. Open `http://127.0.0.1:5100`, register, then grant yourself admin rights **from the server console** (registration never grants admin):

   ```bash
   flask --app app make-admin <your-username>
   ```

   Configure the LM Studio address, model, context size and response reserve in the admin panel. The default server-side address is `127.0.0.1:1234`.

The SQLite database is created at `instance/app.db` and uploads are stored in `static/uploads/`; neither is tracked by Git. New columns added by updates are applied automatically at startup (a lightweight schema upgrade); full Alembic migrations are still on the roadmap.

### Deployment notes

- **Run a single process.** The generation queue and the login rate limiter live in process memory; multiple workers would break shared concurrency and cancellation. Scale with `THREADS`, not with more processes. An external queue is a separate roadmap item.
- `/healthz` returns `{"status": "ok"}` for health checks.
- All state-changing requests (including JSON/fetch) require a CSRF token; the frontend sends it automatically via the `X-CSRFToken` header.
- **IP bans affect everyone behind that IP** (shared NAT/proxy). Prefer username bans when possible. Banned users cannot create or modify characters, chats and messages.
- Passwords must be at least 8 characters; login attempts are rate-limited per IP+username; logout is POST-only.
- Backups merge by natural keys (username, creator+name, …), never overwrite existing passwords, skip records with broken references, and commit atomically. The restore upload size is limited by `MAX_CONTENT_LENGTH_MB`.

## Tests

Run backend regression tests with `python -m unittest discover -s tests -v`. They use temporary databases and a stubbed model, not a real LM Studio server. The markdown renderer's XSS tests run on Node (`node tests/test_markdown.js`) and are also invoked by the unittest suite when Node is available.

For a manual end-to-end check without a real model, start the stub `python tests/fake_lm_studio.py 12345` and point the admin settings at `127.0.0.1:12345`.

## Icons

The interface icons that previously used Nerd Font now use a local SVG sprite from [Lucide](https://lucide.dev/). License: [static/ICON-LICENSE.txt](static/ICON-LICENSE.txt). Decorative emoji remain in the interface.

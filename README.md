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

3. Set a random session secret and start the app:

   ```bash
   export SECRET_KEY="$(python -c 'import secrets; print(secrets.token_hex(32))')"
   python app.py
   ```

   On Windows, set `SECRET_KEY` using your shell's syntax. Keep the same secret across restarts to preserve sessions.
4. Open `http://127.0.0.1:5100`, register and configure the LM Studio address and model in the admin panel. The default server-side address is `127.0.0.1:1234`.

The SQLite database is created at `instance/app.db` and uploads are stored in `static/uploads/`; neither is tracked by Git. The first person to register the username `dimasbotyara` receives administrator privileges. For local experiments register it yourself, and replace this mechanism before deploying.

> **Warning:** the current entry point enables Flask debug and listens on all interfaces; the fallback secret is insecure. Do not expose the application to the internet without addressing its security issues. See the [audit](docs/AUDIT.md) (in Russian) for remaining findings and priorities.

## Tests

Run backend regression tests with `python -m unittest discover -s tests -v`. They use temporary databases and a stubbed model, not a real LM Studio server.

## Icons

The interface icons that previously used Nerd Font now use a local SVG sprite from [Lucide](https://lucide.dev/). License: [static/ICON-LICENSE.txt](static/ICON-LICENSE.txt). Decorative emoji remain in the interface.

import json
import math
import threading

import requests
from flask import current_app, has_app_context

from i18n import get_locale, t, translate
from models import SiteSettings
from services.placeholders import apply_placeholders


class LLMError(Exception):
    """Структурированная ошибка LLM (аудит п. 25).

    Отделяется от текста модели: не попадает в историю чата и не
    списывает токены, а уходит клиенту отдельным SSE-событием error.
    """


def _timeouts():
    if has_app_context():
        return (
            current_app.config.get('LM_STUDIO_CONNECT_TIMEOUT', 5),
            current_app.config.get('LM_STUDIO_READ_TIMEOUT', 120),
        )
    return 5, 120


def get_lm_studio_base_url(host=None, port=None):
    settings = SiteSettings.get_settings()
    host = (host or settings.lm_studio_host).strip()
    port = port or settings.lm_studio_port
    # IPv6 literals must be bracketed in URLs.
    if ':' in host and not host.startswith('['):
        host = f'[{host}]'
    return f"http://{host}:{port}"


def get_available_models(host=None, port=None):
    """Получить список доступных моделей из указанного сервера LM Studio."""
    try:
        base_url = get_lm_studio_base_url(host, port)
        connect_timeout, _ = _timeouts()
        response = requests.get(f"{base_url}/v1/models", timeout=(connect_timeout, 10))
        if response.status_code == 200:
            data = response.json()
            models = []
            for model in data.get('data', []):
                models.append(model.get('id', ''))
            return models
    except Exception as e:
        current_app.logger.warning(f"Ошибка получения моделей: {e}")
    return []


def estimate_tokens(text):
    """Консервативно оценить число токенов без привязки к токенизатору.

    Для обычного текста эвристика учитывает частые различия между
    письменностями: около 1.5 символа на токен для кириллицы, 4 для
    латиницы и один символ для CJK. Цифры, пунктуация и пробелы вносят
    небольшой резерв. Это по-прежнему оценка, а не точное значение API.
    """
    if not text:
        return 0

    weighted_chars = 0.0
    for char in text:
        codepoint = ord(char)
        if (0x0400 <= codepoint <= 0x052F or 0x2DE0 <= codepoint <= 0x2DFF
                or 0xA640 <= codepoint <= 0xA69F):
            weighted_chars += 2 / 3  # примерно 1.5 кириллического символа на токен
        elif char.isascii() and char.isalpha():
            weighted_chars += 1 / 4  # примерно 4 латинских символа на токен
        elif char.isalpha() and (
                0x4E00 <= codepoint <= 0x9FFF
                or 0x3040 <= codepoint <= 0x30FF
                or 0xAC00 <= codepoint <= 0xD7AF):
            weighted_chars += 1
        elif char.isalpha():
            weighted_chars += 1 / 2
        elif char.isspace():
            weighted_chars += 1 / 4
        elif char.isdigit():
            weighted_chars += 1 / 2
        else:
            weighted_chars += 1 / 2
    return max(1, math.ceil(weighted_chars))


# Сколько токенов нужно на один ход игрока: с запасом на префикс чата,
# служебные токены и разметку ролей поверх оценки по длине текста.
TURN_OVERHEAD_TOKENS = 16
MIN_CONTEXT_FOR_A_TURN = 64


def estimate_context_usage(chat, character, settings):
    """Сколько контекста занято и сколько останется после нового хода.

    Считает так же, как build_messages: системный промпт (включая
    первое сообщение персонажа) + история без приветствия и невыбранных
    вариантов, обрезанная с конца по бюджету. Возвращает словарь для
    индикатора заполнения контекста в чате:

        context_size, used (system+history), history_tokens,
        system_tokens, max_response_tokens, left (сколько останется в
        истории после добавления хода «среднего» пользователя).

    Оценка приблизительная (как и сам бюджет в build_messages), но
    достаточная, чтобы игрок увидел приближение к вытеснению истории.
    """
    from models import Message

    # Человекочитаемые языковые метки не зависят от языка: индикатор
    # важнее точного совпадения с системным промптом. Берём русский
    # шаблон длиннее — оценка будет консервативной (с запасом).
    tr = lambda key, **params: translate('ru', key, **params)  # noqa: E731
    parts = []
    if settings.global_system_prompt:
        parts.append(settings.global_system_prompt)
    if character.behavior:
        parts.append(tr('prompt.role_with_behavior', name=character.name, behavior=character.behavior))
    else:
        parts.append(tr('prompt.role', name=character.name))
    if character.appearance:
        parts.append(tr('prompt.appearance', appearance=character.appearance))
    if character.first_message:
        parts.append(tr('prompt.first_message', message=character.first_message))
    parts.append(tr('prompt.reply_language'))
    system_tokens = estimate_tokens('\n\n'.join(parts))

    context_size = settings.context_size or 8000
    max_response = settings.max_response_tokens or 2048
    available = context_size - max_response - system_tokens

    all_messages = Message.query.filter_by(chat_id=chat.id).order_by(
        Message.created_at.asc(), Message.id.asc()).all()
    all_messages = active_variant_messages(all_messages)
    history_tokens = 0
    if available > 0:
        for msg in reversed(all_messages):
            if msg.role == 'system' or msg.is_greeting:
                continue
            tokens = estimate_tokens(msg.content)
            if history_tokens + tokens > available:
                break
            history_tokens += tokens

    turn = TURN_OVERHEAD_TOKENS + 20  # ~40 символов среднего сообщения
    left = max(0, available - history_tokens - turn)
    return {
        'context_size': context_size,
        'system_tokens': system_tokens,
        'history_tokens': history_tokens,
        'used': system_tokens + history_tokens,
        'max_response_tokens': max_response,
        'left': left,
    }


def build_messages(chat, user, character, settings, lang=None):
    """
    Собирает массив сообщений для LM Studio.

    Бюджет контекста берётся из настроек (context_size) с обязательным
    резервом под ответ модели (max_response_tokens) — аудит п. 22.
    Роли строго чередуются user/assistant после system; первое
    сообщение после system — user.

    Язык системного промпта: параметр ``lang`` (фоновая генерация берёт
    язык пользователя заранее) или язык текущего запроса. Шаблоны
    живут в i18n.py — раньше склейки были жёстко на русском и сбивали
    небольшие модели в англоязычных диалогах.
    """
    from models import Message

    tr = lambda key, **params: translate(lang or get_locale(), key, **params)  # noqa: E731
    # {{char}}/{{user}} в пользовательских текстах (план, этап 5).
    user_name = user.get_display_name() if user.show_name_to_ai else ''
    fill = lambda text: apply_placeholders(text, character.name, user_name)  # noqa: E731

    # === Собираем системный промпт ===
    system_parts = []

    # 1. Глобальный системный промпт
    if settings.global_system_prompt:
        system_parts.append(fill(settings.global_system_prompt))

    # 2. Персонализация пользователя
    if user.personalization:
        system_parts.append(tr('prompt.user_preferences', preferences=fill(user.personalization)))

    # 3. Промпт персонажа
    if character.behavior:
        system_parts.append(tr('prompt.role_with_behavior', name=character.name,
                               behavior=fill(character.behavior)))
    else:
        system_parts.append(tr('prompt.role', name=character.name))

    # 4. Внешность персонажа
    if character.appearance:
        system_parts.append(tr('prompt.appearance', appearance=fill(character.appearance)))

    # 5. Имя пользователя
    if user.show_name_to_ai:
        system_parts.append(tr('prompt.user_name', name=user_name))

    # 6. Первое сообщение персонажа — встраиваем в системный промпт
    #    чтобы не нарушать чередование ролей
    if character.first_message:
        system_parts.append(tr('prompt.first_message', message=fill(character.first_message)))

    # 7. Язык ответа: явное указание помогает маленьким моделям не
    #    «сползать» на язык системного промпта.
    system_parts.append(tr('prompt.reply_language'))

    system_prompt = "\n\n".join(system_parts)

    # === Бюджет токенов (аудит п. 22) ===
    system_tokens = estimate_tokens(system_prompt)
    context_size = settings.context_size or 8000
    response_reserve = settings.max_response_tokens or 2048
    available_tokens = context_size - response_reserve - system_tokens
    if available_tokens <= 0:
        raise ValueError(tr(
            'error.prompt_too_long',
            system=system_tokens, context=context_size, reserve=response_reserve))

    # === Собираем историю чата ===
    all_messages = Message.query.filter_by(chat_id=chat.id).order_by(
        Message.created_at.asc(), Message.id.asc()).all()

    # Лишние варианты ответа (свайпы) в контекст не попадают — только
    # выбранный пользователем вариант (у остальных тот же created_at,
    # поэтому порядок выбора определяет активный).
    all_messages = active_variant_messages(all_messages)

    # Приветствие пропускаем по явному флагу (аудит п. 24): оно уже в
    # системном промпте. Для старых записей без флага — только самая
    # первая запись чата, совпадающая с текущим приветствием.
    filtered_messages = []
    for idx, msg in enumerate(all_messages):
        if msg.role == 'system':
            continue
        if msg.is_greeting:
            continue
        if (idx == 0 and msg.role == 'assistant' and character.first_message
                and msg.content.strip() == character.first_message.strip()):
            continue
        filtered_messages.append(msg)

    # === Обрезаем по токенам (с конца) ===
    history = []
    total_tokens = 0
    for msg in reversed(filtered_messages):
        msg_tokens = estimate_tokens(msg.content)
        if total_tokens + msg_tokens > available_tokens:
            break
        history.insert(0, {
            "role": msg.role,
            "content": msg.content
        })
        total_tokens += msg_tokens

    # === Гарантируем правильное чередование ролей ===
    fixed_history = fix_role_alternation(history)

    # === Финальный массив ===
    messages = [{"role": "system", "content": system_prompt}]
    messages.extend(fixed_history)

    return messages, total_tokens + system_tokens


def active_variant_messages(messages):
    """Убирает из истории невыбранные варианты ответа (свайпы).

    Сообщения отсортированы по (created_at, id), поэтому активный вариант
    группы — последний: он и остаётся. В группу входят основной ответ
    (variant_of = NULL, id = base) и все варианты, ссылающиеся на него,
    — в историю попадает ровно одно сообщение группы. Сами варианты в
    базе не удаляются: пользователь переключается между ними стрелками.
    """
    def base_of(msg):
        return msg.variant_of if msg.variant_of is not None else msg.id

    last_in_group = {}
    for msg in messages:
        last_in_group[base_of(msg)] = msg.id
    return [msg for msg in messages if last_in_group[base_of(msg)] == msg.id]


def fix_role_alternation(history):
    """
    Гарантирует строгое чередование user/assistant без искусственных
    вставок (аудит п. 23):
    - подряд идущие сообщения одной роли склеиваются в одно;
    - ведущие assistant убираются (приветствие уже в системном промпте);
    - хвостовой assistant без нового user убирается — генерация должна
      отвечать на сообщение пользователя, а не продолжать свой же текст.
    """
    if not history:
        return []

    merged = []
    for msg in history:
        if merged and merged[-1]['role'] == msg['role']:
            merged[-1] = {
                'role': msg['role'],
                'content': merged[-1]['content'] + '\n\n' + msg['content'],
            }
        else:
            merged.append({'role': msg['role'], 'content': msg['content']})

    while merged and merged[0]['role'] != 'user':
        merged.pop(0)
    while merged and merged[-1]['role'] != 'user':
        merged.pop()

    return merged


def stream_chat_completion(messages, model, cancel_flag=None, max_tokens=2048,
                           temperature=0.8, top_p=None, usage_sink=None):
    """
    Потоковая генерация через LM Studio API.

    Yields: куски текста модели. Ошибки подключения/API поднимаются как
    LLMError (аудит п. 25), а не подмешиваются в текст ответа.

    Отмена (аудит п. 12): отдельный watcher закрывает HTTP-соединение,
    как только выставлен cancel_flag, не дожидаясь следующей строки
    или таймаута чтения.

    temperature/top_p — параметры сэмплинга из настроек сайта (план,
    этап 5); top_p=None означает «отдать решение серверу LM Studio».

    usage_sink (план, этап 5): если передан словарь, запрашивается usage
    в потоке (stream_options.include_usage), и фактические
    prompt/completion/total_tokens последнего чанка записываются в него —
    индикатор контекста покажет точные значения вместо оценки «≈».
    usage_sink=None — параметр usage не отправляется. Серверы, не знающие
    stream_options, отвечают 400/422: запрос повторяется один раз без
    него, генерация не ломается, токены остаются NULL.
    """
    base_url = get_lm_studio_base_url()
    connect_timeout, read_timeout = _timeouts()

    payload = {
        "model": model,
        "messages": messages,
        "stream": True,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    if top_p is not None:
        payload["top_p"] = top_p
    if usage_sink is not None:
        payload["stream_options"] = {"include_usage": True}

    response = None
    watcher_stop = threading.Event()

    def cancelled():
        return cancel_flag is not None and cancel_flag.is_set()

    try:
        response = requests.post(
            f"{base_url}/v1/chat/completions",
            json=payload,
            stream=True,
            timeout=(connect_timeout, read_timeout),
        )

        if response.status_code in (400, 422) and 'stream_options' in payload:
            # Несовместимый сервер отверг параметр usage-диагностики:
            # один повтор без него, чтобы генерация не страдала.
            try:
                response.close()
            except Exception:
                pass
            payload.pop('stream_options', None)
            response = requests.post(
                f"{base_url}/v1/chat/completions",
                json=payload,
                stream=True,
                timeout=(connect_timeout, read_timeout),
            )

        if response.status_code != 200:
            body = response.text[:300]
            raise LLMError(t('error.llm_api', status=response.status_code, body=body))

        if cancel_flag is not None:
            def watch():
                while not watcher_stop.wait(0.2):
                    if cancel_flag.is_set():
                        try:
                            response.close()
                        except Exception:
                            pass
                        return
            threading.Thread(target=watch, daemon=True, name='llm-cancel-watcher').start()

        for line in response.iter_lines():
            if cancelled():
                break

            if line:
                line_str = line.decode('utf-8')
                if line_str.startswith('data: '):
                    data_str = line_str[6:]
                    if data_str.strip() == '[DONE]':
                        break
                    try:
                        data = json.loads(data_str)
                    except json.JSONDecodeError:
                        continue
                    usage = data.get('usage')
                    if usage_sink is not None and isinstance(usage, dict):
                        for key in ('prompt_tokens', 'completion_tokens', 'total_tokens'):
                            value = usage.get(key)
                            if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
                                usage_sink[key] = value
                    # Финальный чанк usage приходит с пустым choices — без дельты.
                    choices = data.get('choices') or [{}]
                    delta = (choices[0].get('delta') or {})
                    content = delta.get('content', '')
                    if content:
                        yield content

    except requests.exceptions.ConnectionError:
        if not cancelled():
            raise LLMError(t('error.llm_connect'))
    except requests.exceptions.Timeout:
        raise LLMError(t('error.llm_timeout'))
    except requests.exceptions.RequestException as e:
        # Закрытие соединения watcher'ом при отмене тоже даёт ошибку чтения.
        if not cancelled():
            raise LLMError(t('error.llm_connection', error=e))
    finally:
        watcher_stop.set()
        if response is not None:
            try:
                response.close()
            except Exception:
                pass


def generate_chat_title(first_user_message, first_bot_message, model, lang=None):
    """Генерирует название чата на языке пользователя (i18n, prompt.*)."""
    base_url = get_lm_studio_base_url()
    connect_timeout, _ = _timeouts()

    messages = [
        {
            "role": "user",
            "content": translate(
                lang or get_locale(), 'prompt.title_request',
                bot=first_bot_message[:150], user=first_user_message[:150],
            )
        }
    ]

    try:
        response = requests.post(
            f"{base_url}/v1/chat/completions",
            json={
                "model": model,
                "messages": messages,
                "max_tokens": 20,
                "temperature": 0.5,
            },
            timeout=(connect_timeout, 15)
        )

        if response.status_code == 200:
            data = response.json()
            title = data['choices'][0]['message']['content'].strip()
            # Берём только первую строку и чистим
            title = title.split('\n')[0].strip()
            title = title.strip('"\'«».,!?')
            if len(title) > 2:
                return title[:80]
    except Exception as e:
        if has_app_context():
            current_app.logger.warning(f"Ошибка генерации названия: {e}")

    return ""

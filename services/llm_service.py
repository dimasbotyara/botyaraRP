import json
import threading

import requests
from flask import current_app, has_app_context

from models import SiteSettings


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


def get_lm_studio_base_url():
    settings = SiteSettings.get_settings()
    return f"http://{settings.lm_studio_host}:{settings.lm_studio_port}"


def get_available_models():
    """Получить список доступных моделей из LM Studio."""
    try:
        base_url = get_lm_studio_base_url()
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
    """
    Примерная оценка количества токенов.
    Для русского ~1.5 символа на токен, для английского ~4.
    Среднее ~2.5 для смешанного.
    """
    if not text:
        return 0
    return max(1, len(text) // 2)


def build_messages(chat, user, character, settings):
    """
    Собирает массив сообщений для LM Studio.

    Бюджет контекста берётся из настроек (context_size) с обязательным
    резервом под ответ модели (max_response_tokens) — аудит п. 22.
    Роли строго чередуются user/assistant после system; первое
    сообщение после system — user.
    """
    from models import Message

    # === Собираем системный промпт ===
    system_parts = []

    # 1. Глобальный системный промпт
    if settings.global_system_prompt:
        system_parts.append(settings.global_system_prompt)

    # 2. Персонализация пользователя
    if user.personalization:
        system_parts.append(f"Предпочтения пользователя по стилю общения: {user.personalization}")

    # 3. Промпт персонажа
    if character.behavior:
        system_parts.append(f"Ты играешь роль персонажа по имени {character.name}. {character.behavior}")
    else:
        system_parts.append(f"Ты играешь роль персонажа по имени {character.name}.")

    # 4. Внешность персонажа
    if character.appearance:
        system_parts.append(f"Твоя внешность: {character.appearance}")

    # 5. Имя пользователя
    if user.show_name_to_ai:
        display_name = user.get_display_name()
        system_parts.append(f"Имя собеседника: {display_name}")

    # 6. Первое сообщение персонажа — встраиваем в системный промпт
    #    чтобы не нарушать чередование ролей
    if character.first_message:
        system_parts.append(f"Твоё первое сообщение при начале разговора было: \"{character.first_message}\"")

    system_prompt = "\n\n".join(system_parts)

    # === Бюджет токенов (аудит п. 22) ===
    system_tokens = estimate_tokens(system_prompt)
    context_size = settings.context_size or 8000
    response_reserve = settings.max_response_tokens or 2048
    available_tokens = context_size - response_reserve - system_tokens
    if available_tokens <= 0:
        raise ValueError(
            'Системный промпт не помещается в контекст модели: '
            f'промпт ~{system_tokens} токенов, контекст {context_size}, '
            f'резерв ответа {response_reserve}. Увеличьте размер контекста '
            'или сократите промпты в настройках.'
        )

    # === Собираем историю чата ===
    all_messages = Message.query.filter_by(chat_id=chat.id).order_by(
        Message.created_at.asc(), Message.id.asc()).all()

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


def stream_chat_completion(messages, model, cancel_flag=None, max_tokens=2048):
    """
    Потоковая генерация через LM Studio API.

    Yields: куски текста модели. Ошибки подключения/API поднимаются как
    LLMError (аудит п. 25), а не подмешиваются в текст ответа.

    Отмена (аудит п. 12): отдельный watcher закрывает HTTP-соединение,
    как только выставлен cancel_flag, не дожидаясь следующей строки
    или таймаута чтения.
    """
    base_url = get_lm_studio_base_url()
    connect_timeout, read_timeout = _timeouts()

    payload = {
        "model": model,
        "messages": messages,
        "stream": True,
        "temperature": 0.8,
        "max_tokens": max_tokens,
    }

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

        if response.status_code != 200:
            body = response.text[:300]
            raise LLMError(f"Ошибка API LM Studio: {response.status_code} — {body}")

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
                        delta = data.get('choices', [{}])[0].get('delta', {})
                        content = delta.get('content', '')
                        if content:
                            yield content
                    except json.JSONDecodeError:
                        continue

    except requests.exceptions.ConnectionError:
        if not cancelled():
            raise LLMError('Не удалось подключиться к LM Studio. Проверьте адрес и запуск сервера в настройках.')
    except requests.exceptions.Timeout:
        raise LLMError('Превышено время ожидания ответа от LM Studio.')
    except requests.exceptions.RequestException as e:
        # Закрытие соединения watcher'ом при отмене тоже даёт ошибку чтения.
        if not cancelled():
            raise LLMError(f'Ошибка соединения с LM Studio: {e}')
    finally:
        watcher_stop.set()
        if response is not None:
            try:
                response.close()
            except Exception:
                pass


def generate_chat_title(first_user_message, first_bot_message, model):
    """Генерирует название чата."""
    base_url = get_lm_studio_base_url()
    connect_timeout, _ = _timeouts()

    messages = [
        {
            "role": "user",
            "content": (
                "Ты генератор названий. Придумай ОДНО короткое название (2-4 слова) для ролплей-чата. "
                "Отвечай ТОЛЬКО названием. Без кавычек, без пояснений, без нумерации. "
                "Язык — такой же как в диалоге.\n\n"
                f"Бот сказал: {first_bot_message[:150]}\n"
                f"Пользователь ответил: {first_user_message[:150]}\n\n"
                "Название:"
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

import requests
import json
from models import SiteSettings, db


def get_lm_studio_base_url():
    settings = SiteSettings.get_settings()
    return f"http://{settings.lm_studio_host}:{settings.lm_studio_port}"


def get_available_models():
    """Получить список доступных моделей из LM Studio."""
    try:
        base_url = get_lm_studio_base_url()
        response = requests.get(f"{base_url}/v1/models", timeout=5)
        if response.status_code == 200:
            data = response.json()
            models = []
            for model in data.get('data', []):
                models.append(model.get('id', ''))
            return models
    except Exception as e:
        print(f"Ошибка получения моделей: {e}")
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
    ВАЖНО: роли должны строго чередоваться user/assistant/user/assistant
    после system. Первое сообщение после system должно быть user.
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

    # === Считаем токены ===
    system_tokens = estimate_tokens(system_prompt)
    max_context_tokens = 8000
    available_tokens = max_context_tokens - system_tokens

    # === Собираем историю чата ===
    all_messages = Message.query.filter_by(chat_id=chat.id).order_by(Message.created_at.asc()).all()

    # Фильтруем: пропускаем первое сообщение assistant если оно совпадает с first_message
    # (оно уже в системном промпте)
    filtered_messages = []
    skipped_first = False
    for msg in all_messages:
        if (not skipped_first and
            msg.role == 'assistant' and
            character.first_message and
            msg.content.strip() == character.first_message.strip()):
            skipped_first = True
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
    # После system первое сообщение ДОЛЖНО быть user
    # Роли должны чередоваться: user, assistant, user, assistant...
    fixed_history = fix_role_alternation(history)

    # === Финальный массив ===
    messages = [{"role": "system", "content": system_prompt}]
    messages.extend(fixed_history)

    return messages, total_tokens + system_tokens


def fix_role_alternation(history):
    """
    Гарантирует строгое чередование user/assistant.
    - Первое сообщение должно быть user
    - Не может быть два user или два assistant подряд
    - Последнее сообщение должно быть user (мы ждём ответ assistant)
    """
    if not history:
        return history

    fixed = []
    expected_role = 'user'  # Первое после system должно быть user

    for msg in history:
        if msg['role'] == expected_role:
            fixed.append(msg)
            expected_role = 'assistant' if expected_role == 'user' else 'user'
        elif msg['role'] == 'user' and expected_role == 'assistant':
            # Пропущен assistant — вставляем пустышку
            fixed.append({"role": "assistant", "content": "..."})
            fixed.append(msg)
            expected_role = 'assistant'
        elif msg['role'] == 'assistant' and expected_role == 'user':
            # Пропущен user — вставляем пустышку
            fixed.append({"role": "user", "content": "..."})
            fixed.append(msg)
            expected_role = 'user'

    # Последнее сообщение должно быть user
    if fixed and fixed[-1]['role'] != 'user':
        # Убираем последнее assistant если после него нет user
        # (значит мы отправили без нового сообщения — не должно случиться)
        pass

    return fixed


def stream_chat_completion(messages, model, cancel_flag=None):
    """
    Потоковая генерация через LM Studio API.
    Yields: куски текста по мере генерации.
    """
    base_url = get_lm_studio_base_url()

    payload = {
        "model": model,
        "messages": messages,
        "stream": True,
        "temperature": 0.8,
        "max_tokens": 2048,
    }

    try:
        response = requests.post(
            f"{base_url}/v1/chat/completions",
            json=payload,
            stream=True,
            timeout=120
        )

        if response.status_code != 200:
            yield f"Ошибка API: {response.status_code} - {response.text}"
            return

        for line in response.iter_lines():
            if cancel_flag and cancel_flag.is_set():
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
        yield "Ошибка: Не удалось подключиться к LM Studio. Проверьте настройки."
    except requests.exceptions.Timeout:
        yield "Ошибка: Превышено время ожидания ответа от LM Studio."
    except Exception as e:
        yield f"Ошибка: {str(e)}"


def generate_chat_title(first_user_message, first_bot_message, model):
    """Генерирует название чата."""
    base_url = get_lm_studio_base_url()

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
            timeout=15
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
        print(f"Ошибка генерации названия: {e}")

    return ""

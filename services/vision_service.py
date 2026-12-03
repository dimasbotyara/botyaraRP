import base64
import json
import os
import threading

import requests
from flask import current_app, has_app_context

from models import SiteSettings
from services.jobs import JobCancelled


def generate_appearance_description(image_path, cancel_flag=None):
    """
    Генерирует описание внешности персонажа по аватарке через Vision модель.
    Возвращает (success: bool, result: str).

    Отмена (аудит п. 50): watcher закрывает HTTP-соединение, как только
    выставлен cancel_flag, не дожидаясь ответа модели или таймаута.
    """
    settings = SiteSettings.get_settings()

    if not settings.vision_enabled or not settings.vision_model:
        return False, "Vision модель не настроена"

    # Читаем и кодируем изображение в base64
    try:
        with open(image_path, 'rb') as f:
            image_data = base64.b64encode(f.read()).decode('utf-8')
    except Exception as e:
        return False, f"Ошибка чтения файла: {str(e)}"

    # Определяем MIME тип
    ext = os.path.splitext(image_path)[1].lower()
    mime_types = {
        '.jpg': 'image/jpeg',
        '.jpeg': 'image/jpeg',
        '.png': 'image/png',
        '.gif': 'image/gif',
        '.webp': 'image/webp',
    }
    mime_type = mime_types.get(ext, 'image/png')

    base_url = f"http://{settings.lm_studio_host}:{settings.lm_studio_port}"

    messages = [
        {
            "role": "user",
            "content": [
                {
                    "type": "text",
                    "text": "Опиши внешность персонажа на этом изображении на русском языке. "
                            "Опиши подробно: пол, примерный возраст, цвет и длину волос, цвет глаз, "
                            "телосложение, одежду, особые приметы и аксессуары. "
                            "Пиши только описание внешности, без вступлений и лишних слов. "
                            "Не используй фразы вроде 'На изображении' или 'Я вижу'."
                },
                {
                    "type": "image_url",
                    "image_url": {
                        "url": f"data:{mime_type};base64,{image_data}"
                    }
                }
            ]
        }
    ]

    if has_app_context():
        connect_timeout = current_app.config.get('LM_STUDIO_CONNECT_TIMEOUT', 5)
        read_timeout = current_app.config.get('VISION_TIMEOUT', 120)
    else:
        connect_timeout, read_timeout = 5, 120

    response = None
    watcher_stop = threading.Event()

    def cancelled():
        return cancel_flag is not None and cancel_flag.is_set()

    try:
        response = requests.post(
            f"{base_url}/v1/chat/completions",
            json={
                "model": settings.vision_model,
                "messages": messages,
                "max_tokens": 500,
                "temperature": 0.3,
                "stream": True,
            },
            stream=True,
            timeout=(connect_timeout, read_timeout),
        )

        if cancelled():
            raise JobCancelled()

        if response.status_code != 200:
            return False, f"Ошибка API: {response.status_code}"

        if cancel_flag is not None:
            def watch():
                while not watcher_stop.wait(0.2):
                    if cancel_flag.is_set():
                        try:
                            response.close()
                        except Exception:
                            pass
                        return
            threading.Thread(target=watch, daemon=True, name='vision-cancel-watcher').start()

        # Сервер отвечает SSE-потоком: накапливаем дельты описания.
        description = ''
        for line in response.iter_lines():
            if cancelled():
                raise JobCancelled()
            if not line:
                continue
            line_str = line.decode('utf-8')
            if not line_str.startswith('data: '):
                continue
            data_str = line_str[6:]
            if data_str.strip() == '[DONE]':
                break
            try:
                data = json.loads(data_str)
                delta = data.get('choices', [{}])[0].get('delta', {})
                description += delta.get('content', '')
            except json.JSONDecodeError:
                continue

        if cancelled():
            raise JobCancelled()
        description = description.strip()
        if not description:
            return False, 'Модель не вернула описание'
        return True, description

    except JobCancelled:
        raise
    except requests.exceptions.ConnectionError:
        if cancelled():
            raise JobCancelled()
        return False, "Не удалось подключиться к LM Studio"
    except requests.exceptions.Timeout:
        return False, "Превышено время ожидания"
    except requests.exceptions.RequestException as e:
        if cancelled():
            raise JobCancelled()
        return False, f"Ошибка: {str(e)}"
    except Exception as e:
        if cancelled():
            raise JobCancelled()
        return False, f"Ошибка: {str(e)}"
    finally:
        watcher_stop.set()
        if response is not None:
            try:
                response.close()
            except Exception:
                pass

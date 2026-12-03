import base64
import os

import requests

from models import SiteSettings


def generate_appearance_description(image_path):
    """
    Генерирует описание внешности персонажа по аватарке через Vision модель.
    Возвращает (success: bool, result: str)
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

    try:
        response = requests.post(
            f"{base_url}/v1/chat/completions",
            json={
                "model": settings.vision_model,
                "messages": messages,
                "max_tokens": 500,
                "temperature": 0.3,
            },
            timeout=60
        )

        if response.status_code == 200:
            data = response.json()
            description = data['choices'][0]['message']['content'].strip()
            return True, description
        else:
            return False, f"Ошибка API: {response.status_code}"

    except requests.exceptions.ConnectionError:
        return False, "Не удалось подключиться к LM Studio"
    except requests.exceptions.Timeout:
        return False, "Превышено время ожидания"
    except Exception as e:
        return False, f"Ошибка: {str(e)}"

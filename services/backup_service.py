import os
import zipfile
import json
import shutil
import tempfile
from datetime import datetime
from models import (
    db, User, SiteSettings, Character, Chat, Message,
    Ban, ActivityLog
)


def create_backup(upload_folder, db_path):
    """
    Создаёт ZIP-бэкап:
    - backup.json — все данные из БД
    - uploads/ — все аватарки
    Возвращает путь к ZIP-файлу.
    """
    timestamp = datetime.utcnow().strftime('%Y%m%d_%H%M%S')
    backup_filename = f'backup_{timestamp}.zip'
    backup_dir = tempfile.mkdtemp()
    backup_path = os.path.join(backup_dir, backup_filename)

    # Собираем данные из БД
    data = {
        'version': 1,
        'created_at': datetime.utcnow().isoformat(),
        'site_settings': export_site_settings(),
        'users': export_users(),
        'characters': export_characters(),
        'chats': export_chats(),
        'messages': export_messages(),
        'bans': export_bans(),
        'activity_logs': export_logs(),
    }

    # Создаём ZIP
    with zipfile.ZipFile(backup_path, 'w', zipfile.ZIP_DEFLATED) as zf:
        # Записываем JSON
        json_str = json.dumps(data, ensure_ascii=False, indent=2, default=str)
        zf.writestr('backup.json', json_str)

        # Записываем аватарки
        if os.path.exists(upload_folder):
            for filename in os.listdir(upload_folder):
                filepath = os.path.join(upload_folder, filename)
                if os.path.isfile(filepath):
                    zf.write(filepath, f'uploads/{filename}')

    return backup_path


def restore_backup(zip_path, upload_folder):
    """
    Восстанавливает из ZIP-бэкапа.
    - Данные БД перезаписываются
    - Картинки: если файл изменён — перезаписывается, если уже есть такой же — пропускается
    - Новые картинки добавляются
    Возвращает (success: bool, message: str, stats: dict)
    """
    stats = {
        'users_restored': 0,
        'characters_restored': 0,
        'chats_restored': 0,
        'messages_restored': 0,
        'bans_restored': 0,
        'images_added': 0,
        'images_updated': 0,
        'images_skipped': 0,
    }

    try:
        with zipfile.ZipFile(zip_path, 'r') as zf:
            # Читаем JSON
            if 'backup.json' not in zf.namelist():
                return False, 'Файл backup.json не найден в архиве', stats

            json_str = zf.read('backup.json').decode('utf-8')
            data = json.loads(json_str)

            if data.get('version') != 1:
                return False, f'Неподдерживаемая версия бэкапа: {data.get("version")}', stats

            # === Восстанавливаем настройки сайта ===
            restore_site_settings(data.get('site_settings', {}))

            # === Восстанавливаем пользователей ===
            stats['users_restored'] = restore_users(data.get('users', []))

            # === Восстанавливаем персонажей ===
            stats['characters_restored'] = restore_characters(data.get('characters', []))

            # === Восстанавливаем чаты ===
            stats['chats_restored'] = restore_chats(data.get('chats', []))

            # === Восстанавливаем сообщения ===
            stats['messages_restored'] = restore_messages(data.get('messages', []))

            # === Восстанавливаем баны ===
            stats['bans_restored'] = restore_bans(data.get('bans', []))

            # === Восстанавливаем картинки ===
            os.makedirs(upload_folder, exist_ok=True)

            for name in zf.namelist():
                if name.startswith('uploads/') and not name.endswith('/'):
                    filename = os.path.basename(name)
                    if not filename:
                        continue

                    dest_path = os.path.join(upload_folder, filename)
                    file_data = zf.read(name)

                    if os.path.exists(dest_path):
                        # Сравниваем размер файла
                        existing_size = os.path.getsize(dest_path)
                        new_size = len(file_data)

                        if existing_size == new_size:
                            # Дополнительно сравниваем содержимое
                            with open(dest_path, 'rb') as f:
                                existing_data = f.read()
                            if existing_data == file_data:
                                stats['images_skipped'] += 1
                                continue

                        # Файл изменён — перезаписываем
                        with open(dest_path, 'wb') as f:
                            f.write(file_data)
                        stats['images_updated'] += 1
                    else:
                        # Новый файл
                        with open(dest_path, 'wb') as f:
                            f.write(file_data)
                        stats['images_added'] += 1

        db.session.commit()
        return True, 'Бэкап успешно восстановлен', stats

    except json.JSONDecodeError as e:
        db.session.rollback()
        return False, f'Ошибка парсинга JSON: {str(e)}', stats
    except Exception as e:
        db.session.rollback()
        return False, f'Ошибка восстановления: {str(e)}', stats


# ============================================================
# ЭКСПОРТ ФУНКЦИИ
# ============================================================

def export_site_settings():
    s = SiteSettings.get_settings()
    return {
        'site_name': s.site_name,
        'lm_studio_host': s.lm_studio_host,
        'lm_studio_port': s.lm_studio_port,
        'rp_model': s.rp_model,
        'vision_model': s.vision_model,
        'vision_enabled': s.vision_enabled,
        'global_system_prompt': s.global_system_prompt,
        'default_token_limit': s.default_token_limit,
    }


def export_users():
    users = []
    for u in User.query.all():
        users.append({
            'id': u.id,
            'username': u.username,
            'password_hash': u.password_hash,
            'display_name': u.display_name,
            'show_name_to_ai': u.show_name_to_ai,
            'personalization': u.personalization,
            'accent_color': u.accent_color,
            'theme': u.theme,
            'token_limit_per_hour': u.token_limit_per_hour,
            'tokens_used_this_hour': u.tokens_used_this_hour,
            'token_usage_reset_at': u.token_usage_reset_at.isoformat() if u.token_usage_reset_at else None,
            'last_ip': u.last_ip,
            'is_admin': u.is_admin,
            'created_at': u.created_at.isoformat() if u.created_at else None,
        })
    return users


def export_characters():
    chars = []
    for c in Character.query.all():
        chars.append({
            'id': c.id,
            'name': c.name,
            'avatar_filename': c.avatar_filename,
            'first_message': c.first_message,
            'behavior': c.behavior,
            'appearance': c.appearance,
            'is_private': c.is_private,
            'creator_id': c.creator_id,
            'created_at': c.created_at.isoformat() if c.created_at else None,
        })
    return chars


def export_chats():
    chats = []
    for ch in Chat.query.all():
        chats.append({
            'id': ch.id,
            'title': ch.title,
            'user_id': ch.user_id,
            'character_id': ch.character_id,
            'created_at': ch.created_at.isoformat() if ch.created_at else None,
            'updated_at': ch.updated_at.isoformat() if ch.updated_at else None,
        })
    return chats


def export_messages():
    messages = []
    for m in Message.query.all():
        messages.append({
            'id': m.id,
            'chat_id': m.chat_id,
            'role': m.role,
            'content': m.content,
            'rating': m.rating,
            'is_cancelled': m.is_cancelled,
            'created_at': m.created_at.isoformat() if m.created_at else None,
        })
    return messages


def export_bans():
    bans = []
    for b in Ban.query.all():
        bans.append({
            'id': b.id,
            'user_id': b.user_id,
            'banned_ip': b.banned_ip,
            'reason': b.reason,
            'is_permanent': b.is_permanent,
            'expires_at': b.expires_at.isoformat() if b.expires_at else None,
            'created_at': b.created_at.isoformat() if b.created_at else None,
            'banned_by': b.banned_by,
        })
    return bans


def export_logs():
    logs = []
    for l in ActivityLog.query.order_by(ActivityLog.created_at.desc()).limit(1000).all():
        logs.append({
            'id': l.id,
            'level': l.level,
            'category': l.category,
            'message': l.message,
            'user_id': l.user_id,
            'ip_address': l.ip_address,
            'created_at': l.created_at.isoformat() if l.created_at else None,
        })
    return logs


# ============================================================
# ИМПОРТ (ВОССТАНОВЛЕНИЕ) ФУНКЦИИ
# ============================================================

def parse_datetime(dt_str):
    """Парсит ISO datetime строку."""
    if not dt_str:
        return None
    try:
        return datetime.fromisoformat(dt_str)
    except (ValueError, TypeError):
        return None


def restore_site_settings(data):
    if not data:
        return
    s = SiteSettings.get_settings()
    s.site_name = data.get('site_name', s.site_name)
    s.lm_studio_host = data.get('lm_studio_host', s.lm_studio_host)
    s.lm_studio_port = data.get('lm_studio_port', s.lm_studio_port)
    s.rp_model = data.get('rp_model', s.rp_model)
    s.vision_model = data.get('vision_model', s.vision_model)
    s.vision_enabled = data.get('vision_enabled', s.vision_enabled)
    s.global_system_prompt = data.get('global_system_prompt', s.global_system_prompt)
    s.default_token_limit = data.get('default_token_limit', s.default_token_limit)
    db.session.flush()


def restore_users(users_data):
    count = 0
    for u_data in users_data:
        existing = User.query.filter_by(username=u_data['username']).first()
        if existing:
            # Обновляем существующего (кроме пароля если уже есть)
            existing.display_name = u_data.get('display_name', existing.display_name)
            existing.show_name_to_ai = u_data.get('show_name_to_ai', existing.show_name_to_ai)
            existing.personalization = u_data.get('personalization', existing.personalization)
            existing.accent_color = u_data.get('accent_color', existing.accent_color)
            existing.theme = u_data.get('theme', existing.theme)
            existing.token_limit_per_hour = u_data.get('token_limit_per_hour', existing.token_limit_per_hour)
            existing.is_admin = u_data.get('is_admin', existing.is_admin)
        else:
            user = User(
                username=u_data['username'],
                password_hash=u_data['password_hash'],
                display_name=u_data.get('display_name', ''),
                show_name_to_ai=u_data.get('show_name_to_ai', True),
                personalization=u_data.get('personalization', ''),
                accent_color=u_data.get('accent_color', 'mauve'),
                theme=u_data.get('theme', 'dark'),
                token_limit_per_hour=u_data.get('token_limit_per_hour', 32000),
                last_ip=u_data.get('last_ip', ''),
                is_admin=u_data.get('is_admin', False),
                created_at=parse_datetime(u_data.get('created_at')) or datetime.utcnow(),
            )
            db.session.add(user)
            count += 1

    db.session.flush()
    return count


def restore_characters(chars_data):
    count = 0
    for c_data in chars_data:
        # Проверяем по id и имени
        existing = Character.query.get(c_data['id'])
        if existing:
            existing.name = c_data.get('name', existing.name)
            existing.avatar_filename = c_data.get('avatar_filename', existing.avatar_filename)
            existing.first_message = c_data.get('first_message', existing.first_message)
            existing.behavior = c_data.get('behavior', existing.behavior)
            existing.appearance = c_data.get('appearance', existing.appearance)
            existing.is_private = c_data.get('is_private', existing.is_private)
        else:
            char = Character(
                name=c_data['name'],
                avatar_filename=c_data.get('avatar_filename', ''),
                first_message=c_data.get('first_message', ''),
                behavior=c_data.get('behavior', ''),
                appearance=c_data.get('appearance', ''),
                is_private=c_data.get('is_private', False),
                creator_id=c_data.get('creator_id', 1),
                created_at=parse_datetime(c_data.get('created_at')) or datetime.utcnow(),
            )
            db.session.add(char)
            count += 1

    db.session.flush()
    return count


def restore_chats(chats_data):
    count = 0
    for ch_data in chats_data:
        existing = Chat.query.get(ch_data['id'])
        if existing:
            existing.title = ch_data.get('title', existing.title)
        else:
            chat = Chat(
                title=ch_data.get('title', ''),
                user_id=ch_data.get('user_id', 1),
                character_id=ch_data.get('character_id', 1),
                created_at=parse_datetime(ch_data.get('created_at')) or datetime.utcnow(),
                updated_at=parse_datetime(ch_data.get('updated_at')) or datetime.utcnow(),
            )
            db.session.add(chat)
            count += 1

    db.session.flush()
    return count


def restore_messages(messages_data):
    count = 0
    for m_data in messages_data:
        existing = Message.query.get(m_data['id'])
        if not existing:
            msg = Message(
                chat_id=m_data.get('chat_id', 1),
                role=m_data.get('role', 'user'),
                content=m_data.get('content', ''),
                rating=m_data.get('rating', 0),
                is_cancelled=m_data.get('is_cancelled', False),
                created_at=parse_datetime(m_data.get('created_at')) or datetime.utcnow(),
            )
            db.session.add(msg)
            count += 1

    db.session.flush()
    return count


def restore_bans(bans_data):
    count = 0
    for b_data in bans_data:
        existing = Ban.query.get(b_data['id'])
        if not existing:
            ban = Ban(
                user_id=b_data.get('user_id'),
                banned_ip=b_data.get('banned_ip', ''),
                reason=b_data.get('reason', ''),
                is_permanent=b_data.get('is_permanent', False),
                expires_at=parse_datetime(b_data.get('expires_at')),
                created_at=parse_datetime(b_data.get('created_at')) or datetime.utcnow(),
                banned_by=b_data.get('banned_by'),
            )
            db.session.add(ban)
            count += 1

    db.session.flush()
    return count

import json
import os
import shutil
import stat
import tempfile
import warnings
import zipfile
from datetime import datetime

from PIL import Image

from i18n import t
from models import ActivityLog, Ban, Character, Chat, Message, SiteSettings, User, db
from services.avatar_storage import avatar_path, is_safe_avatar_filename
from services.timeutils import iso_utc, to_storage, utcnow

# Верхние границы распакованного содержимого. Лимит HTTP-тела защищает
# только сжатый архив, поэтому проверяем также metadata и реальные байты.
MAX_BACKUP_ENTRIES = 20_000
MAX_BACKUP_ARCHIVE_BYTES = 272 * 1024 * 1024
MAX_BACKUP_JSON_BYTES = 64 * 1024 * 1024
MAX_BACKUP_TOTAL_BYTES = 256 * 1024 * 1024
MAX_BACKUP_IMAGE_BYTES = 10 * 1024 * 1024
MAX_BACKUP_COMPRESSION_RATIO = 500
MAX_BACKUP_IMAGE_PIXELS = 20_000_000

_IMAGE_FORMAT_BY_EXTENSION = {
    '.gif': 'GIF',
    '.jpeg': 'JPEG',
    '.jpg': 'JPEG',
    '.png': 'PNG',
    '.webp': 'WEBP',
}


class BackupArchiveError(ValueError):
    """Архив не соответствует допустимому формату/лимитам восстановления."""


def _read_zip_member_limited(archive, info, limit):
    """Читает ZIP member потоково и не принимает больше заданного лимита."""
    chunks = []
    total = 0
    with archive.open(info, 'r') as source:
        while True:
            chunk = source.read(min(64 * 1024, limit - total + 1))
            if not chunk:
                break
            total += len(chunk)
            if total > limit:
                raise BackupArchiveError('member exceeds limit')
            chunks.append(chunk)
    if total != info.file_size:
        raise BackupArchiveError('member size does not match archive metadata')
    return b''.join(chunks)


def _validate_backup_members(archive):
    """Проверяет центральный каталог ZIP до парсинга/извлечения данных."""
    infos = archive.infolist()
    if len(infos) > MAX_BACKUP_ENTRIES:
        raise BackupArchiveError('too many archive entries')

    if not any(not info.is_dir() and info.filename == 'backup.json' for info in infos):
        raise KeyError('backup.json')

    backup_info = None
    image_infos = {}
    total_size = 0
    for info in infos:
        name = info.filename
        mode = info.external_attr >> 16
        if stat.S_ISLNK(mode):
            raise BackupArchiveError('symbolic links are not allowed')
        if info.flag_bits & 0x1:
            raise BackupArchiveError('encrypted members are not supported')
        if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            raise BackupArchiveError('unsupported compression method')
        if info.file_size < 0 or info.compress_size < 0:
            raise BackupArchiveError('invalid archive size')

        total_size += info.file_size
        if total_size > MAX_BACKUP_TOTAL_BYTES:
            raise BackupArchiveError('archive expanded size exceeds limit')
        if info.file_size and (
            info.compress_size == 0
            or info.file_size > info.compress_size * MAX_BACKUP_COMPRESSION_RATIO
        ):
            raise BackupArchiveError('suspicious compression ratio')

        if info.is_dir():
            if name != 'uploads/':
                raise BackupArchiveError('unexpected directory entry')
            continue

        if name == 'backup.json':
            if backup_info is not None or info.file_size > MAX_BACKUP_JSON_BYTES:
                raise BackupArchiveError('invalid or oversized backup.json')
            backup_info = info
            continue

        if not name.startswith('uploads/'):
            raise BackupArchiveError('unexpected archive member')
        filename = name[len('uploads/'):]
        if not is_safe_avatar_filename(filename) or filename in image_infos:
            raise BackupArchiveError('invalid or duplicate image filename')
        if info.file_size > MAX_BACKUP_IMAGE_BYTES:
            raise BackupArchiveError('image exceeds limit')
        image_infos[filename] = info

    if backup_info is None:
        raise KeyError('backup.json')
    return backup_info, image_infos


def _stage_and_validate_images(archive, image_infos, staging_folder):
    """Потоково сохраняет изображения во временную папку и проверяет их."""
    staged = {}
    for filename, info in image_infos.items():
        stage_path = os.path.join(staging_folder, filename)
        _read_zip_member_to_file(archive, info, stage_path, MAX_BACKUP_IMAGE_BYTES)
        expected_format = _IMAGE_FORMAT_BY_EXTENSION[os.path.splitext(filename)[1].lower()]
        try:
            with warnings.catch_warnings():
                warnings.simplefilter('error', Image.DecompressionBombWarning)
                with Image.open(stage_path) as image:
                    if image.format != expected_format:
                        raise BackupArchiveError('image format does not match filename')
                    if image.width * image.height > MAX_BACKUP_IMAGE_PIXELS:
                        raise BackupArchiveError('image dimensions exceed limit')
                    image.verify()
        except BackupArchiveError:
            raise
        except (Image.DecompressionBombError, Image.DecompressionBombWarning, OSError, ValueError) as exc:
            raise BackupArchiveError('invalid image data') from exc
        staged[filename] = stage_path
    return staged


def _read_zip_member_to_file(archive, info, destination, limit):
    total = 0
    with archive.open(info, 'r') as source, open(destination, 'xb') as output:
        while True:
            chunk = source.read(min(64 * 1024, limit - total + 1))
            if not chunk:
                break
            total += len(chunk)
            if total > limit:
                raise BackupArchiveError('image exceeds limit')
            output.write(chunk)
    if total != info.file_size:
        raise BackupArchiveError('image size does not match archive metadata')


def _install_staged_image(staged_path, upload_folder, filename):
    """Атомарно переносит уже проверенное изображение в uploads."""
    destination = avatar_path(upload_folder, filename)
    if not destination:
        raise BackupArchiveError('unsafe image destination')
    os.makedirs(upload_folder, exist_ok=True)

    existed = os.path.isfile(destination)
    if existed and _files_equal(staged_path, destination):
        return 'skipped'

    fd, temporary_path = tempfile.mkstemp(prefix='.restore-', suffix='.tmp', dir=upload_folder)
    try:
        with os.fdopen(fd, 'wb') as output, open(staged_path, 'rb') as source:
            shutil.copyfileobj(source, output, length=64 * 1024)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary_path, destination)
    except Exception:
        try:
            os.unlink(temporary_path)
        except OSError:
            pass
        raise
    return 'updated' if existed else 'added'


def _files_equal(first, second):
    """Сравнивает два файла без чтения целиком в память."""
    try:
        if os.path.getsize(first) != os.path.getsize(second):
            return False
        with open(first, 'rb') as left, open(second, 'rb') as right:
            while True:
                a = left.read(64 * 1024)
                b = right.read(64 * 1024)
                if a != b:
                    return False
                if not a:
                    return True
    except OSError:
        return False


def create_backup(upload_folder, db_path):
    """
    Создаёт ZIP-бэкап:
    - backup.json — все данные из БД
    - uploads/ — все аватарки
    Возвращает путь к ZIP-файлу.
    """
    now = utcnow()
    timestamp = now.strftime('%Y%m%d_%H%M%S')
    backup_filename = f'backup_{timestamp}.zip'
    backup_dir = tempfile.mkdtemp()
    backup_path = os.path.join(backup_dir, backup_filename)

    # Собираем данные из БД
    data = {
        'version': 1,
        'created_at': iso_utc(now),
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

        # Записываем только допустимые файлы аватаров из закрытого хранилища.
        if os.path.isdir(upload_folder):
            for filename in sorted(os.listdir(upload_folder)):
                filepath = avatar_path(upload_folder, filename)
                if filepath and os.path.isfile(filepath):
                    zf.write(filepath, f'uploads/{filename}')

    return backup_path


def _validate_backup_data(data):
    if not isinstance(data, dict) or data.get('version') != 1:
        version = data.get('version') if isinstance(data, dict) else None
        return False, version

    for section in ('users', 'characters', 'chats', 'messages', 'bans'):
        value = data.get(section, [])
        if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
            raise BackupArchiveError(f'invalid section: {section}')
    if not isinstance(data.get('site_settings', {}), dict):
        raise BackupArchiveError('invalid site settings')
    return True, None


def restore_backup(zip_path, upload_folder):
    """
    Восстанавливает из ZIP-бэкапа с предварительной проверкой размеров,
    состава и изображений. До успешного preflight данные БД не меняются.

    Семантика слияния и атомарность БД сохраняются: все записи коммитятся
    один раз в конце; изображения сначала проходят проверку в staging,
    а затем устанавливаются атомарной заменой.

    Возвращает (success: bool, message: str, stats: dict).
    """
    stats = {
        'users_restored': 0,
        'characters_restored': 0,
        'chats_restored': 0,
        'messages_restored': 0,
        'bans_restored': 0,
        'skipped_invalid': 0,
        'images_added': 0,
        'images_updated': 0,
        'images_skipped': 0,
        'images_failed': 0,
    }

    with tempfile.TemporaryDirectory(prefix='botyararp-restore-') as staging_folder:
        try:
            # Ограничиваем и сам архив: ZipFile читает центральный каталог
            # целиком до того, как можно проверить число его записей.
            if os.path.getsize(zip_path) > MAX_BACKUP_ARCHIVE_BYTES:
                raise BackupArchiveError('archive file exceeds limit')
            with zipfile.ZipFile(zip_path, 'r') as archive:
                try:
                    backup_info, image_infos = _validate_backup_members(archive)
                except KeyError:
                    return False, t('backup.no_json'), stats

                raw_json = _read_zip_member_limited(archive, backup_info, MAX_BACKUP_JSON_BYTES)
                data = json.loads(raw_json.decode('utf-8'))
                supported, version = _validate_backup_data(data)
                if not supported:
                    return False, t('backup.unsupported_version', version=version), stats
                staged_images = _stage_and_validate_images(archive, image_infos, staging_folder)
        except zipfile.BadZipFile:
            db.session.rollback()
            return False, t('backup.bad_zip'), stats
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            db.session.rollback()
            return False, t('backup.json_error', error=exc), stats
        except BackupArchiveError:
            db.session.rollback()
            return False, t('backup.archive_limits_exceeded'), stats
        except Exception as exc:
            db.session.rollback()
            return False, t('backup.restore_error', error=exc), stats

        # === Одна транзакция БД: до preflight выше ни одна запись не менялась ===
        try:
            available_avatar_names = set(staged_images)
            for c_data in data.get('characters', []):
                filename = c_data.get('avatar_filename')
                path = avatar_path(upload_folder, filename)
                if path and os.path.isfile(path):
                    available_avatar_names.add(filename)

            restore_site_settings(data.get('site_settings', {}))
            user_map = restore_users(data.get('users', []), stats)
            char_map = restore_characters(
                data.get('characters', []), user_map, stats,
                available_avatar_names=available_avatar_names,
            )
            chat_map = restore_chats(data.get('chats', []), user_map, char_map, stats)
            restore_messages(data.get('messages', []), chat_map, stats)
            restore_bans(data.get('bans', []), user_map, stats)
            db.session.commit()
        except Exception as exc:
            db.session.rollback()
            return False, t('backup.restore_error', error=exc), stats

        # === Файлы устанавливаются только после успешного commit БД ===
        try:
            os.makedirs(upload_folder, exist_ok=True)
            for filename, staged_path in staged_images.items():
                try:
                    outcome = _install_staged_image(staged_path, upload_folder, filename)
                    stats[f'images_{outcome}'] += 1
                except Exception:
                    stats['images_failed'] += 1
        except Exception as exc:
            return True, t('backup.images_error', error=exc), stats

    message = t('backup.restored')
    if stats['skipped_invalid']:
        message += ' ' + t('backup.skipped_invalid', count=stats['skipped_invalid'])
    if stats['images_failed']:
        message += ' ' + t('backup.images_failed', count=stats['images_failed'])
    return True, message, stats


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
        'context_size': s.context_size,
        'max_response_tokens': s.max_response_tokens,
        'temperature': s.temperature,
        'top_p': s.top_p,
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
            'language': u.language,
            'token_limit_per_hour': u.token_limit_per_hour,
            'tokens_used_this_hour': u.tokens_used_this_hour,
            'token_usage_reset_at': iso_utc(u.token_usage_reset_at) or None,
            'last_ip': u.last_ip,
            'is_admin': u.is_admin,
            'created_at': iso_utc(u.created_at) or None,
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
            'created_at': iso_utc(c.created_at) or None,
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
            'created_at': iso_utc(ch.created_at) or None,
            'updated_at': iso_utc(ch.updated_at) or None,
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
            'is_greeting': m.is_greeting,
            'variant_of': m.variant_of,
            'created_at': iso_utc(m.created_at) or None,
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
            'expires_at': iso_utc(b.expires_at) or None,
            'created_at': iso_utc(b.created_at) or None,
            'banned_by': b.banned_by,
        })
    return bans


def export_logs():
    logs = []
    for entry in ActivityLog.query.order_by(ActivityLog.created_at.desc()).limit(1000).all():
        logs.append({
            'id': entry.id,
            'level': entry.level,
            'category': entry.category,
            'message': entry.message,
            'user_id': entry.user_id,
            'ip_address': entry.ip_address,
            'created_at': iso_utc(entry.created_at) or None,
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
        # Бэкапы с явной зоной (+00:00 / Z) приводим к UTC без зоны —
        # в базе хранится именно такое время.
        return to_storage(datetime.fromisoformat(dt_str))
    except (ValueError, TypeError):
        return None


def restore_site_settings(data):
    if not data or not isinstance(data, dict):
        return
    s = SiteSettings.query.first()
    if not s:
        s = SiteSettings()
        db.session.add(s)
    raw_site_name = data.get('site_name', s.site_name)
    if isinstance(raw_site_name, str) and raw_site_name.strip().lower() == 'ai roleplay':
        raw_site_name = 'botyaraRP'
    s.site_name = raw_site_name
    s.lm_studio_host = data.get('lm_studio_host', s.lm_studio_host)
    s.lm_studio_port = data.get('lm_studio_port', s.lm_studio_port)
    s.rp_model = data.get('rp_model', s.rp_model)
    s.vision_model = data.get('vision_model', s.vision_model)
    s.vision_enabled = data.get('vision_enabled', s.vision_enabled)
    s.global_system_prompt = data.get('global_system_prompt', s.global_system_prompt)
    s.default_token_limit = data.get('default_token_limit', s.default_token_limit)
    if data.get('context_size'):
        s.context_size = data['context_size']
    if data.get('max_response_tokens'):
        s.max_response_tokens = data['max_response_tokens']
    if data.get('temperature') is not None:
        s.temperature = data['temperature']
    if 'top_p' in data:
        s.top_p = data['top_p']
    db.session.flush()


def restore_users(users_data, stats):
    """Сопоставление по логину; возвращает карту id бэкапа → локальный id."""
    user_map = {}
    for u_data in users_data:
        username = u_data.get('username')
        if not username:
            stats['skipped_invalid'] += 1
            continue
        existing = User.query.filter_by(username=username).first()
        if existing:
            # Обновляем существующего; пароль НЕ трогаем.
            existing.display_name = u_data.get('display_name', existing.display_name)
            existing.show_name_to_ai = u_data.get('show_name_to_ai', existing.show_name_to_ai)
            existing.personalization = u_data.get('personalization', existing.personalization)
            existing.accent_color = u_data.get('accent_color', existing.accent_color)
            existing.theme = u_data.get('theme', existing.theme)
            existing.language = u_data.get('language', existing.language)
            existing.token_limit_per_hour = u_data.get('token_limit_per_hour', existing.token_limit_per_hour)
            existing.is_admin = u_data.get('is_admin', existing.is_admin)
            user_map[u_data.get('id')] = existing.id
        else:
            if not u_data.get('password_hash'):
                stats['skipped_invalid'] += 1
                continue
            user = User(
                username=username,
                password_hash=u_data['password_hash'],
                display_name=u_data.get('display_name', ''),
                show_name_to_ai=u_data.get('show_name_to_ai', True),
                personalization=u_data.get('personalization', ''),
                accent_color=u_data.get('accent_color', 'mauve'),
                theme=u_data.get('theme', 'dark'),
                language=u_data.get('language'),
                token_limit_per_hour=u_data.get('token_limit_per_hour', 32000),
                last_ip=u_data.get('last_ip', ''),
                is_admin=u_data.get('is_admin', False),
                created_at=parse_datetime(u_data.get('created_at')) or utcnow(),
            )
            db.session.add(user)
            db.session.flush()
            user_map[u_data.get('id')] = user.id
            stats['users_restored'] += 1

    db.session.flush()
    return user_map


def restore_characters(chars_data, user_map, stats, available_avatar_names=None):
    """Сопоставление по (создатель, имя); возвращает карту id."""
    char_map = {}
    for c_data in chars_data:
        name = c_data.get('name')
        creator_local = user_map.get(c_data.get('creator_id'))
        if not name or creator_local is None:
            stats['skipped_invalid'] += 1
            continue

        avatar_filename = c_data.get('avatar_filename', '') or ''
        if not is_safe_avatar_filename(avatar_filename):
            avatar_filename = None
        elif available_avatar_names is not None and avatar_filename not in available_avatar_names:
            avatar_filename = None

        existing = Character.query.filter_by(creator_id=creator_local, name=name).first()
        if existing:
            if avatar_filename is not None:
                existing.avatar_filename = avatar_filename
            existing.first_message = c_data.get('first_message', existing.first_message)
            existing.behavior = c_data.get('behavior', existing.behavior)
            existing.appearance = c_data.get('appearance', existing.appearance)
            existing.is_private = c_data.get('is_private', existing.is_private)
            char_map[c_data.get('id')] = existing.id
        else:
            char = Character(
                name=name,
                avatar_filename=avatar_filename or '',
                first_message=c_data.get('first_message', ''),
                behavior=c_data.get('behavior', ''),
                appearance=c_data.get('appearance', ''),
                is_private=c_data.get('is_private', False),
                creator_id=creator_local,
                created_at=parse_datetime(c_data.get('created_at')) or utcnow(),
            )
            db.session.add(char)
            db.session.flush()
            char_map[c_data.get('id')] = char.id
            stats['characters_restored'] += 1

    db.session.flush()
    return char_map


def restore_chats(chats_data, user_map, char_map, stats):
    """Сопоставление по (пользователь, персонаж, дата создания); карта id."""
    chat_map = {}
    for ch_data in chats_data:
        user_local = user_map.get(ch_data.get('user_id'))
        char_local = char_map.get(ch_data.get('character_id'))
        if user_local is None or char_local is None:
            stats['skipped_invalid'] += 1
            continue

        created = parse_datetime(ch_data.get('created_at'))
        query = Chat.query.filter_by(user_id=user_local, character_id=char_local)
        if created:
            existing = query.filter_by(created_at=created).first()
        else:
            existing = query.filter_by(title=ch_data.get('title', '')).first()

        if existing:
            existing.title = ch_data.get('title', existing.title)
            chat_map[ch_data.get('id')] = existing.id
        else:
            chat = Chat(
                title=ch_data.get('title', ''),
                user_id=user_local,
                character_id=char_local,
                created_at=created or utcnow(),
                updated_at=parse_datetime(ch_data.get('updated_at')) or utcnow(),
            )
            db.session.add(chat)
            db.session.flush()
            chat_map[ch_data.get('id')] = chat.id
            stats['chats_restored'] += 1

    db.session.flush()
    return chat_map


def restore_messages(messages_data, chat_map, stats):
    """Дедупликация по (чат, роль, дата, текст).

    Возвращает карту id бэкапа -> локальный id: по ней восстанавливаются
    ссылки variant_of у вариантов ответа (свайпы) — вторым проходом,
    когда все сообщения уже получили локальные id.
    """
    message_map = {}
    pending_variants = []
    for m_data in messages_data:
        chat_local = chat_map.get(m_data.get('chat_id'))
        content = m_data.get('content')
        if chat_local is None or not content or m_data.get('role') not in ('user', 'assistant', 'system'):
            stats['skipped_invalid'] += 1
            continue

        created = parse_datetime(m_data.get('created_at')) or utcnow()
        existing = Message.query.filter_by(
            chat_id=chat_local, role=m_data['role'], created_at=created, content=content).first()
        if existing:
            message_map[m_data.get('id')] = existing.id
            continue

        message = Message(
            chat_id=chat_local,
            role=m_data['role'],
            content=content,
            rating=m_data.get('rating', 0),
            is_cancelled=m_data.get('is_cancelled', False),
            is_greeting=m_data.get('is_greeting', False),
            created_at=created,
        )
        db.session.add(message)
        db.session.flush()
        message_map[m_data.get('id')] = message.id
        # Варианты ответа (свайпы) ссылаются на основной ответ; ссылка
        # восстанавливается вторым проходом после всех сообщений.
        if m_data.get('variant_of') is not None:
            pending_variants.append((message, m_data.get('variant_of')))
        stats['messages_restored'] += 1

    db.session.flush()

    # Второй проход: привязка вариантов к основным ответам.
    for message, backup_base_id in pending_variants:
        base_id = message_map.get(backup_base_id)
        if base_id and base_id != message.id:
            message.variant_of = base_id
        else:
            stats['skipped_invalid'] += 1

    db.session.flush()
    return message_map


def restore_bans(bans_data, user_map, stats):
    for b_data in bans_data:
        user_local = user_map.get(b_data.get('user_id')) if b_data.get('user_id') is not None else None
        if b_data.get('user_id') is not None and user_local is None:
            stats['skipped_invalid'] += 1
            continue
        banned_ip = b_data.get('banned_ip', '')
        if user_local is None and not banned_ip:
            stats['skipped_invalid'] += 1
            continue

        created = parse_datetime(b_data.get('created_at')) or utcnow()
        existing = Ban.query.filter_by(
            user_id=user_local, banned_ip=banned_ip, created_at=created).first()
        if existing:
            continue

        db.session.add(Ban(
            user_id=user_local,
            banned_ip=banned_ip,
            reason=b_data.get('reason', ''),
            is_permanent=b_data.get('is_permanent', False),
            expires_at=parse_datetime(b_data.get('expires_at')),
            created_at=created,
            banned_by=user_map.get(b_data.get('banned_by')),
        ))
        stats['bans_restored'] += 1

    db.session.flush()

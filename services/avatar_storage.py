"""Безопасное локальное хранилище аватаров персонажей.

Пользовательские файлы находятся вне Flask static root. Публичные аватары
отдаются отдельным маршрутом, а приватные — только после проверки доступа.
"""
import errno
import filecmp
import logging
import os
import re
import shutil
import uuid

logger = logging.getLogger(__name__)

_ALLOWED_AVATAR_EXTENSIONS = {'.gif', '.jpeg', '.jpg', '.png', '.webp'}
_SAFE_FILENAME = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.-]{0,254}$')


def is_safe_avatar_filename(filename):
    """Разрешает только простой basename ожидаемого формата аватара."""
    if not isinstance(filename, str) or not filename or len(filename) > 256:
        return False
    if filename in {'.', '..'} or '/' in filename or '\\' in filename or '\x00' in filename:
        return False
    if os.path.basename(filename) != filename or not _SAFE_FILENAME.fullmatch(filename):
        return False
    return os.path.splitext(filename)[1].lower() in _ALLOWED_AVATAR_EXTENSIONS


def avatar_path(upload_folder, filename):
    """Безопасный путь к аватару или None для недопустимого имени/ссылки."""
    if not is_safe_avatar_filename(filename):
        return None

    root = os.path.realpath(upload_folder)
    path = os.path.join(root, filename)
    # Не разрешаем symlink даже если он указывает внутрь хранилища.
    if os.path.islink(path):
        return None
    resolved = os.path.realpath(path)
    try:
        if os.path.commonpath((root, resolved)) != root:
            return None
    except ValueError:
        return None
    return resolved


def _stash_conflict(source, upload_folder):
    """Сохраняет конфликтующее legacy-содержимое вне публичной статики."""
    quarantine = os.path.join(upload_folder, '.legacy-conflicts')
    os.makedirs(quarantine, exist_ok=True)
    name = os.path.basename(source)
    destination = os.path.join(quarantine, f'{uuid.uuid4().hex}-{name}')
    shutil.move(source, destination)
    logger.error(
        'Legacy upload name collision while moving %s; preserved old file at %s',
        source,
        destination,
    )


def _merge_legacy_directory(legacy_folder, upload_folder):
    """Переносит содержимое старого static/uploads в приватное хранилище."""
    for entry in os.scandir(legacy_folder):
        source = entry.path
        if entry.is_symlink():
            # Старые загрузки создавались приложением как обычные файлы.
            # Ссылку нельзя оставлять в public static и нельзя обслуживать как аватар.
            os.unlink(source)
            logger.warning('Removed symlink from legacy public uploads: %s', source)
            continue

        destination = os.path.join(upload_folder, entry.name)
        if not os.path.lexists(destination):
            shutil.move(source, destination)
            continue

        if entry.is_file(follow_symlinks=False) and os.path.isfile(destination):
            try:
                if filecmp.cmp(source, destination, shallow=False):
                    os.unlink(source)
                    continue
            except OSError:
                pass

        # Не перезаписываем данные, уже находящиеся в новом хранилище.
        # Старый файл сохраняется для ручного разрешения коллизии, но уже
        # не доступен из public static и не может быть выбран endpoint'ом.
        _stash_conflict(source, upload_folder)

    try:
        os.rmdir(legacy_folder)
    except FileNotFoundError:
        pass
    except OSError as exc:
        # Остаток в старой папке означал бы, что Flask static всё ещё может
        # отдавать пользовательский файл — не запускаем приложение небезопасно.
        raise RuntimeError(f'Не удалось очистить старую публичную папку загрузок: {legacy_folder}') from exc


def prepare_avatar_storage(upload_folder, legacy_folder, static_folder):
    """Создаёт закрытую папку и переносит данные из прежнего static/uploads.

    При невозможности убрать старую публичную папку запуск прерывается,
    чтобы приложение не продолжило раздавать старые файлы в обход проверок.
    """
    upload_path = os.path.realpath(upload_folder)
    static_path = os.path.realpath(static_folder)
    try:
        inside_static = os.path.commonpath((static_path, upload_path)) == static_path
    except ValueError:
        inside_static = False
    if inside_static:
        raise RuntimeError('UPLOAD_FOLDER должен располагаться вне Flask static folder')

    legacy_path = os.path.abspath(legacy_folder) if legacy_folder else None
    if legacy_path:
        legacy_real = os.path.realpath(legacy_path)
        if legacy_real == upload_path:
            raise RuntimeError('Legacy upload folder не может совпадать с приватным хранилищем')

        if os.path.islink(legacy_path):
            raise RuntimeError(f'Старая папка загрузок является symlink: {legacy_path}')

        if os.path.isdir(legacy_path):
            os.makedirs(os.path.dirname(upload_path), exist_ok=True)
            if not os.path.lexists(upload_path):
                try:
                    # Для типового обновления это атомарно переносит весь каталог.
                    os.replace(legacy_path, upload_path)
                except OSError as exc:
                    if exc.errno != errno.EXDEV:
                        raise
                    os.makedirs(upload_path, exist_ok=True)
                    _merge_legacy_directory(legacy_path, upload_path)
            else:
                os.makedirs(upload_path, exist_ok=True)
                _merge_legacy_directory(legacy_path, upload_path)
        elif os.path.lexists(legacy_path):
            raise RuntimeError(f'Старая папка загрузок не является каталогом: {legacy_path}')

    os.makedirs(upload_path, exist_ok=True)

"""Администраторы из файла admins.txt — единый источник прав.

Файл лежит в корне проекта (путь переопределяется ADMINS_FILE в .env).
Ники можно перечислять как угодно: через пробел, с новой строки, через
запятую или точку с запятой — и всё вместе в одной строке. Строки и
хвосты строк после ``#`` считаются комментариями. Регистр не важен.

Синхронизация двусторонняя:
- файл -> БД: изменения подхватываются «в реальном времени» — фоновый
  поток опрашивает файл раз в секунду, плюс проверка на каждом запросе
  (дёшево: один os.stat, пока файл не менялся);
- БД -> файл: выдача/снятие прав через админку или CLI (flask make-admin /
  revoke-admin) дописывает/убирает ник в файле, сохраняя комментарии.

Ник незнакомца в файле не теряется: пользователь получит права сразу
при регистрации. При первом запуске файл создаётся автоматически и
заполняется текущими администраторами из БД, чтобы никто не потерял
доступ. Если файл удалить — он пересоздастся из текущих админов БД;
чтобы снять права со всех, очистите содержимое файла, не удаляя его.
"""
import logging
import os
import re
import threading

from flask import current_app

logger = logging.getLogger(__name__)

EXT_KEY = 'admins_file'

# Разделители ников: любые пробельные символы, запятые и точки с запятой.
_SPLIT_RE = re.compile(r'[\s,;]+')

_DEFAULT_HEADER = """\
# Администраторы botyaraRP — этот файл управляет правами администратора.
#
# Ники можно писать через пробел, с новой строки, через запятую или
# точку с запятой — можно всё вместе:  alice, bob  carol; dave
# Регистр не важен. Строки после # — комментарии.
#
# Изменения применяются на лету, перезапуск не нужен. Незнакомый ник
# получит права сразу после регистрации. Выдача прав через админку
# тоже обновляет этот файл.
"""

# Одна блокировка на процесс: файл читают/пишут и запросы, и фоновый
# поток, и CLI. Операции короткие, конкуренция минимальна.
_lock = threading.RLock()


def parse_admin_names(text):
    """Список уникальных ников в нижнем регистре, порядок сохраняется."""
    names = []
    seen = set()
    for line in text.splitlines():
        line = line.split('#', 1)[0]
        for token in _SPLIT_RE.split(line):
            name = token.strip().lower()
            if name and name not in seen:
                seen.add(name)
                names.append(name)
    return names


def _stat_signature(path):
    try:
        st = os.stat(path)
        return (st.st_mtime_ns, st.st_size, st.st_ino)
    except OSError:
        return None


def _write_names(path, names):
    """Атомарная запись файла: комментарии сохраняются, ники — по одному."""
    comments = []
    try:
        with open(path, encoding='utf-8') as f:
            comments = [line.rstrip('\n') for line in f if line.lstrip().startswith('#')]
    except OSError:
        pass
    if not comments:
        comments = _DEFAULT_HEADER.rstrip('\n').split('\n')
    content = '\n'.join(comments) + '\n\n' + '\n'.join(sorted(set(names))) + '\n'
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    tmp_path = path + '.tmp'
    with open(tmp_path, 'w', encoding='utf-8') as f:
        f.write(content)
    os.replace(tmp_path, path)


def ensure_admins_file(app):
    """Создаёт admins.txt при отсутствии, сохраняя текущих админов БД."""
    from models import User

    path = app.config['ADMINS_FILE']
    if os.path.exists(path):
        return
    current = [u.username.lower() for u in User.query.filter_by(is_admin=True).all()]
    _write_names(path, current)
    logger.info('admins.txt создан: %s', path)


def read_admin_names(app=None):
    """Свежий список ников из файла (без кеша)."""
    app = app or current_app._get_current_object()
    try:
        with open(app.config['ADMINS_FILE'], encoding='utf-8') as f:
            return parse_admin_names(f.read())
    except FileNotFoundError:
        return []


def is_admin_in_file(username, app=None):
    return username.strip().lower() in set(read_admin_names(app))


def _apply_names(names):
    """Выставляет is_admin в БД по списку ников. Возвращает список изменений."""
    from sqlalchemy import func

    from models import User, db
    from services.log_service import log_activity

    query = User.query.filter(User.is_admin == True)  # noqa: E712 — выражение SQLAlchemy
    if names:
        query = User.query.filter(db.or_(
            User.is_admin == True,  # noqa: E712
            func.lower(User.username).in_(names),
        ))
    granted, revoked = [], []
    for user in query.all():
        should = user.username.lower() in names
        if bool(user.is_admin) != should:
            user.is_admin = should
            (granted if should else revoked).append(user.username)
    if granted or revoked:
        db.session.commit()
        for name in granted:
            log_activity(f'Выданы права администратора (admins.txt): {name}', level='action', category='admin')
        for name in revoked:
            log_activity(f'Сняты права администратора (admins.txt): {name}', level='action', category='admin')
        logger.info('admins.txt: выданы %s, сняты %s', granted or '—', revoked or '—')
    return granted + revoked


def sync_from_file(app=None, force=False):
    """Файл -> БД, если файл изменился (mtime/размер/inode).

    Вызывается на каждом запросе и фоновым потоком; пока файл не
    менялся, вся работа — один os.stat под блокировкой.
    """
    app = app or current_app._get_current_object()
    state = app.extensions.setdefault(EXT_KEY, {})
    path = app.config['ADMINS_FILE']
    with _lock:
        if not os.path.exists(path):
            ensure_admins_file(app)
        signature = _stat_signature(path)
        if not force and signature is not None and signature == state.get('signature'):
            return False
        names = set(read_admin_names(app))
        changed = _apply_names(names)
        # Сигнатуру запоминаем только после успешного применения,
        # иначе сбой БД «проглотил» бы изменение файла.
        state['signature'] = _stat_signature(path)
        return bool(changed)


def set_admin(user, flag, app=None):
    """Выдаёт/снимает права и обновляет admins.txt (БД -> файл).

    Сначала пишем файл, затем БД: если запись файла не удалась, права
    не меняются; если упал commit — следующий sync подтянет БД к файлу.
    """
    from models import db

    app = app or current_app._get_current_object()
    path = app.config['ADMINS_FILE']
    with _lock:
        names = read_admin_names(app)
        username = user.username.lower()
        if flag:
            if username not in names:
                names.append(username)
        else:
            names = [n for n in names if n != username]
        _write_names(path, names)
        user.is_admin = bool(flag)
        db.session.commit()
        state = app.extensions.setdefault(EXT_KEY, {})
        state['signature'] = _stat_signature(path)


def _start_watcher(app):
    """Фоновый поток: применяет изменения файла даже без запросов."""
    state = app.extensions.setdefault(EXT_KEY, {})
    thread = state.get('thread')
    if thread and thread.is_alive():
        return
    stop_event = threading.Event()
    interval = float(app.config.get('ADMINS_WATCH_INTERVAL', 1.0))

    def _loop():
        while not stop_event.wait(interval):
            try:
                with app.app_context():
                    sync_from_file(app)
            except Exception:
                logger.exception('admins.txt: фоновая синхронизация не удалась')

    thread = threading.Thread(target=_loop, name='admins-file-watcher', daemon=True)
    state['stop_event'] = stop_event
    state['thread'] = thread
    thread.start()


def stop_watcher(app):
    state = app.extensions.get(EXT_KEY) or {}
    stop_event = state.get('stop_event')
    if stop_event:
        stop_event.set()


def init_admins(app):
    """Подключает файловый список админов к приложению (вызывает create_app)."""
    app.extensions.setdefault(EXT_KEY, {})
    with app.app_context():
        ensure_admins_file(app)
        sync_from_file(app, force=True)

    @app.before_request
    def _sync_admins_file():
        try:
            sync_from_file(app)
        except Exception:
            logger.exception('admins.txt: синхронизация перед запросом не удалась')

    if app.config.get('ADMINS_FILE_WATCH', True) and not app.testing:
        _start_watcher(app)

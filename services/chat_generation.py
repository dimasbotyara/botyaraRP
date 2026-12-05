"""Очередь и генератор SSE: работа с моделью и сохранение ответа."""

import json
import time

from i18n import t
from models import Chat, Message, User, db
from services.chat_history import _is_default_chat_title, _resolve_variant_group, _variant_group_of_last
from services.llm_service import LLMError, estimate_tokens
from services.queue_service import generation_queue
from services.timeutils import iso_utc, utcnow


def _log_queue_snapshot(app, phase):
    """Диагностика не должна нарушать генерацию, если чтение очереди не удалось."""
    try:
        snapshot = generation_queue.snapshot()
    except Exception as exc:
        app.logger.warning('generation_queue_snapshot_failed phase=%s error_type=%s', phase, type(exc).__name__)
        return
    app.logger.info('generation_queue_snapshot phase=%s running=%d queued=%d',
                    phase, snapshot['running'], snapshot['queued'])


def stream_body(app, task_id, llm_messages, rp_model, max_response_tokens,
                 chat_id_val, user_id_val, chat_title, char_first_message,
                 client_disconnected=None, token_limit_enabled=False,
                 pending_user_tokens=0, prompt_lang=None,
                 temperature=0.8, top_p=None, *, stream_chat_completion, generate_chat_title):
    enqueued_at = time.monotonic()
    # Внутренний queue key включает user/chat id для отмены по префиксу.
    # В логах используем только случайный суффикс, без идентификаторов.
    task_ref = task_id.rsplit('_', 1)[-1]
    ready_event, cancel_flag = generation_queue.enqueue(task_id)
    full_response = ''
    # Фактические токены модели из usage потока (план, этап 5):
    # заполняет stream_chat_completion, хранится на сообщении бота.
    usage_sink = {}
    saved = False
    disconnected = False
    completion = None
    generation_started_at = None
    llm_finished_at = None
    outcome = 'unknown'
    error_type = None
    app.logger.info('generation_queued task_ref=%s position=%s',
                    task_ref, generation_queue.get_position(task_id))
    _log_queue_snapshot(app, 'enqueued')

    def is_disconnected():
        try:
            return client_disconnected is not None and client_disconnected()
        except Exception:
            return False

    def persist(cancelled):
        """Сохраняет ответ (в т.ч. частичный) ровно один раз.

        Если последняя реплика — ответ бота на реплику игрока, новый
        ответ становится ВАРИАНТОМ (свайп «◀ 2/3 ▶»): сам прежний
        ответ остаётся в базе, а вариант хранит variant_of = base_id.
        """
        nonlocal saved
        if saved or not full_response:
            return None
        variant_of = None
        previous = Message.query.filter_by(chat_id=chat_id_val).order_by(
            Message.created_at.asc(), Message.id.asc()).all()
        group = _variant_group_of_last(previous)
        if group is not None:
            variant_of = group[0]
        bot_msg = Message(
            chat_id=chat_id_val,
            role='assistant',
            content=full_response,
            is_cancelled=cancelled,
            variant_of=variant_of,
            # NULL, если сервер не прислал usage (обрыв, старый API):
            # индикатор в этом случае остаётся на оценке «≈».
            prompt_tokens=usage_sink.get('prompt_tokens'),
            completion_tokens=usage_sink.get('completion_tokens'),
        )
        db.session.add(bot_msg)
        chat_obj = db.session.get(Chat, chat_id_val)
        if chat_obj:
            chat_obj.updated_at = utcnow()
        db.session.commit()
        if token_limit_enabled:
            user_obj = db.session.get(User, user_id_val)
            if user_obj:
                user_obj.use_tokens(pending_user_tokens + estimate_tokens(full_response))
        saved = True
        return {'message_id': bot_msg.id, 'created_at': iso_utc(bot_msg.created_at)}

    try:
        position = generation_queue.get_position(task_id)
        if position > 0:
            yield f"data: {json.dumps({'queue_position': position}, ensure_ascii=False)}\n\n"

        while not ready_event.is_set():
            if cancel_flag.is_set():
                outcome = 'cancelled'
                yield f"data: {json.dumps({'cancelled': True}, ensure_ascii=False)}\n\n"
                return
            if is_disconnected():
                outcome = 'disconnected'
                return
            position = generation_queue.get_position(task_id)
            if position > 0:
                yield f"data: {json.dumps({'queue_position': position}, ensure_ascii=False)}\n\n"
            ready_event.wait(timeout=1)

        if cancel_flag.is_set():
            outcome = 'cancelled'
            yield f"data: {json.dumps({'cancelled': True}, ensure_ascii=False)}\n\n"
            return

        generation_started_at = time.monotonic()
        app.logger.info('generation_started task_ref=%s queue_wait_ms=%d',
                        task_ref, round((generation_started_at - enqueued_at) * 1000))

        # Новый вариант ответа должен стать «последним» в порядке
        # (created_at, id): при совпадении времени решает более
        # крупный id — новые сообщения получают id больше.
        completion = stream_chat_completion(
            llm_messages, rp_model, cancel_flag, max_tokens=max_response_tokens,
            temperature=temperature, top_p=top_p, usage_sink=usage_sink)
        try:
            for chunk in completion:
                if cancel_flag.is_set():
                    break
                if is_disconnected():
                    # Клиент ушёл: останавливаем транспорт и сохраняем
                    # то, что успело сгенерироваться, без маркера отмены.
                    disconnected = True
                    cancel_flag.set()
                    break
                full_response += chunk
                yield f"data: {json.dumps({'chunk': chunk}, ensure_ascii=False)}\n\n"
        finally:
            completion.close()
            llm_finished_at = time.monotonic()

        if disconnected:
            outcome = 'disconnected'
            persist(True)
            return

        if cancel_flag.is_set():
            outcome = 'cancelled'
            marker = '\n\n' + t('chat.cancelled_markdown')
            full_response += marker
            yield f"data: {json.dumps({'chunk': marker}, ensure_ascii=False)}\n\n"

        info = persist(cancel_flag.is_set())
        if outcome == 'unknown':
            outcome = 'cancelled' if cancel_flag.is_set() else 'completed'
        if info:
            # cancelled в done: клиент сразу показывает бейдж «прервано»,
            # не дожидаясь перезагрузки страницы.
            done_event = {'done': True, 'cancelled': cancel_flag.is_set(),
                          'variant': _resolve_variant_group(chat_id_val),
                          **info}
            yield f"data: {json.dumps(done_event, ensure_ascii=False)}\n\n"

            # Генерируем название чата если нужно
            if not cancel_flag.is_set() and _is_default_chat_title(chat_title, chat_id_val):
                user_msg = Message.query.filter_by(
                    chat_id=chat_id_val, role='user'
                ).order_by(Message.created_at.asc(), Message.id.asc()).first()

                bot_first = char_first_message or full_response[:200]

                if user_msg:
                    try:
                        title = generate_chat_title(
                            user_msg.content[:200],
                            bot_first[:200],
                            rp_model,
                            lang=prompt_lang,
                        )
                        if title:
                            chat_obj2 = db.session.get(Chat, chat_id_val)
                            if chat_obj2:
                                chat_obj2.title = title
                                db.session.commit()
                            yield f"data: {json.dumps({'new_title': title}, ensure_ascii=False)}\n\n"
                    except Exception as e:
                        app.logger.warning(
                            'chat_title_generation_failed task_ref=%s error_type=%s',
                            task_ref, type(e).__name__,
                        )

    except LLMError as e:
        outcome = 'llm_error'
        error_type = type(e).__name__
        # Структурированная ошибка (аудит п. 25): частичный настоящий
        # ответ сохраняем, текст ошибки в историю не пишем.
        persist(True)
        yield f"data: {json.dumps({'error': str(e)}, ensure_ascii=False)}\n\n"
    except GeneratorExit:
        outcome = 'disconnected'
        # Клиент отключился (аудит п. 11): останавливаем транспорт и
        # сохраняем то, что успело сгенерироваться.
        cancel_flag.set()
        persist(True)
        raise
    except Exception as e:
        outcome = 'error'
        error_type = type(e).__name__
        app.logger.error('generation_failed task_ref=%s error_type=%s',
                         task_ref, error_type)
        persist(True)
        yield f"data: {json.dumps({'error': str(e)}, ensure_ascii=False)}\n\n"
    finally:
        elapsed_ms = round((time.monotonic() - enqueued_at) * 1000)
        queue_wait_ms = (
            round((generation_started_at - enqueued_at) * 1000)
            if generation_started_at is not None else None
        )
        generation_ms = (
            round(((llm_finished_at or time.monotonic()) - generation_started_at) * 1000)
            if generation_started_at is not None else None
        )
        app.logger.info(
            'generation_finished task_ref=%s outcome=%s queue_wait_ms=%s '
            'generation_ms=%s elapsed_ms=%d error_type=%s '
            'prompt_tokens=%s completion_tokens=%s',
            task_ref, outcome, queue_wait_ms, generation_ms, elapsed_ms, error_type or '-',
            usage_sink.get('prompt_tokens', '-'), usage_sink.get('completion_tokens', '-'),
        )
        generation_queue.dequeue(task_id)
        _log_queue_snapshot(app, 'dequeued')
    yield "data: [DONE]\n\n"

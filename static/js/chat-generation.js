/* Состояние потоковой генерации, отмена и восстановление после обрыва. */

var isGenerating = false;
var isSending = false;
var eventSource = null;

function startGeneration() {
    if (!ACTIVE_CHAT_ID) return;
    isGenerating = true;
    variantGroupCache = null;
    updateSendButton();
    showTypingIndicator();
    scrollToBottom(true);

    let rawText = '';
    const qi = document.getElementById('queue-indicator');

    eventSource = ChatApi.generate(ACTIVE_CHAT_ID);
    eventSource.onmessage = function(e) {
        if (e.data === '[DONE]') { finishGeneration(); refreshSidebar(); return; }
        try {
            const d = JSON.parse(e.data);
            // -1 — «не в очереди», 0 — генерируется; показываем только
            // положительную позицию (аудит п. 19).
            if (typeof d.queue_position === 'number' && d.queue_position > 0) {
                qi.style.display='flex';
                document.getElementById('queue-text').textContent=t('chat.queue_position', { n: d.queue_position });
                return;
            }
            if (d.chunk) {
                qi.style.display='none';
                if (!document.getElementById('streaming-content')) appendBotMessageStart();
                rawText += d.chunk;
                const sc = document.getElementById('streaming-content');
                sc.innerHTML = renderMarkdown(rawText);
                sc.dataset.raw = rawText;
                scrollToBottom();
            }
            if (d.done) {
                const sm = document.getElementById('streaming-message');
                if (sm) {
                    sm.dataset.messageId = d.message_id;
                    const ac = document.getElementById('streaming-actions');
                    if (ac) { ac.style.display='flex'; ac.innerHTML=buildBotActions(d.message_id, !d.cancelled); ac.removeAttribute('id'); }
                    const cd = document.getElementById('streaming-content');
                    if (cd) cd.id = `msg-content-${d.message_id}`;
                    const tm = sm.querySelector('time.message-time');
                    if (tm && d.created_at) { tm.dataset.utc = d.created_at; tm.textContent = formatMessageTime(d.created_at); }
                    if (d.cancelled) {
                        // Явная остановка: бейдж «прервано» сразу, без перезагрузки
                        const header = sm.querySelector('.message-bot-header');
                        if (header && !header.querySelector('.message-cancelled-badge')) {
                            const badge = document.createElement('span');
                            badge.className = 'message-cancelled-badge';
                            badge.textContent = t('chat.cancelled_badge');
                            header.appendChild(badge);
                        }
                    }
                    sm.removeAttribute('id');
                    syncRegenerateButtons();
                }
            }
            if (d.variant) updateVariantSwitcher(d.message_id, d.variant);
            if (d.new_title) { const ci=document.querySelector(`[data-chat-id="${ACTIVE_CHAT_ID}"] .chat-title`); if(ci) ci.textContent=d.new_title; document.title=t('chat.page_title', { name: CHARACTER_NAME, site: SITE_NAME }); }
            if (d.error) { appendSystemMessage(d.error, rawText.length > 0); finishGeneration(); syncAfterInterruption(); }
            if (d.cancelled) finishGeneration();
        } catch(err) { console.error('SSE error:',err); }
    };
    eventSource.onerror = () => {
        // Обрыв соединения (аудит п. 11): сервер сохраняет частичный
        // ответ; клиент сообщает об обрыве и предлагает повтор.
        finishGeneration();
        appendSystemMessage(t('js.connection_lost'), true);
        syncAfterInterruption();
    };
}

function finishGeneration() {
    isGenerating = false;
    refreshContextMeter();
    if (eventSource) { eventSource.close(); eventSource=null; }
    updateSendButton();
    document.getElementById('queue-indicator').style.display='none';
    hideTypingIndicator();
    const pending = document.getElementById('streaming-message');
    if (pending) {
        // Незавершённый пузырь без id: помечаем как прерванный.
        const header = pending.querySelector('.message-bot-header');
        if (header && !header.querySelector('.message-cancelled-badge')) {
            const badge = document.createElement('span');
            badge.className = 'message-cancelled-badge';
            badge.textContent = t('chat.cancelled_badge');
            header.appendChild(badge);
        }
        pending.removeAttribute('id');
        pending.querySelector('#streaming-content')?.removeAttribute('id');
        pending.querySelector('#streaming-actions')?.remove();
    }
}

// После обрыва/ошибки перечитываем сообщения с сервера, чтобы пузырь
// получил настоящий id и действия (частичный ответ уже сохранён).
function syncAfterInterruption() {
    if (!ACTIVE_CHAT_ID) return;
    ChatApi.messages(ACTIVE_CHAT_ID)
        .then(r => r.ok ? r.json() : Promise.reject())
        .then(messages => {
            if (!Array.isArray(messages)) return;
            const last = messages[messages.length - 1];
            const orphan = chatMessages.querySelector('[data-message-id="temp-bot"]');
            if (orphan && last && last.role === 'assistant') {
                orphan.dataset.messageId = last.id;
                const content = orphan.querySelector('.message-content');
                if (content) {
                    content.id = `msg-content-${last.id}`;
                    content.dataset.raw = last.content;
                    content.innerHTML = renderMarkdown(last.content);
                }
                const body = orphan.querySelector('.message-bot-body');
                if (body && !body.querySelector('.message-actions')) {
                    const actions = document.createElement('div');
                    actions.className = 'message-actions';
                    actions.innerHTML = buildBotActions(last.id);
                    body.insertBefore(actions, body.querySelector('time.message-time'));
                }
                const tm = orphan.querySelector('time.message-time');
                if (tm && last.created_at) { tm.dataset.utc = last.created_at; tm.textContent = formatMessageTime(last.created_at); }
            }
            refreshSidebar();
        })
        .catch(() => {});
}

function stopGeneration() { ChatApi.cancel(ACTIVE_CHAT_ID); }

function updateSendButton() {
    const btn = document.getElementById('send-btn');
    const ic = document.getElementById('send-icon');
    if (!btn || !ic) return;
    if (isGenerating) {
        ic.innerHTML = '<use href="${ICONS_URL}#stop"></use>';
        btn.onclick = stopGeneration;
        btn.title = t('chat.stop');
        btn.setAttribute('aria-label', t('chat.stop_aria'));
        btn.classList.add('stop-btn');
    } else {
        ic.innerHTML = '<use href="${ICONS_URL}#send"></use>';
        btn.onclick = sendMessage;
        btn.title = t('chat.send');
        btn.setAttribute('aria-label', t('chat.send_aria'));
        btn.classList.remove('stop-btn');
    }
}

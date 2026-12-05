/* ============================================================
   CHAT.JS — страница чата: стриминг SSE, действия с сообщениями,
   сайдбар чатов. Вынесено из inline-скрипта шаблона (план, этап 4):
   браузер кэширует файл между чатами, а CSP может быть строгим.

   Конфигурация приходит из data-атрибутов контейнера .chat-layout
   (см. templates/chat/chat.html):
     data-character-id, data-active-chat-id, data-character-name,
     data-site-name, data-character-avatar-url

   Все top-level объявления — var/function: inline-обработчики
   (onclick="...") должны видеть их в глобальной области.
   ============================================================ */

var CHAT_ROOT = document.querySelector('.chat-layout');
var CHARACTER_ID = Number(CHAT_ROOT.dataset.characterId) || 0;
var ACTIVE_CHAT_ID = CHAT_ROOT.dataset.activeChatId ? Number(CHAT_ROOT.dataset.activeChatId) : null;
var CHARACTER_NAME = CHAT_ROOT.dataset.characterName || '';
var SITE_NAME = CHAT_ROOT.dataset.siteName || '';
var CHARACTER_AVATAR_URL = CHAT_ROOT.dataset.characterAvatarUrl || '';

var isGenerating = false;
var isSending = false;
var eventSource = null;

// ============================================================
// ТЕКСТОВОЕ ПОЛЕ
// ============================================================

var chatInput = document.getElementById('chat-input');
var chatMessages = document.getElementById('chat-messages');
var inputWrapper = document.getElementById('chat-input-wrapper');

function autoResizeInput() {
    if (!chatInput) return;
    chatInput.style.height = 'auto';
    const maxH = 200;
    let h = Math.min(chatInput.scrollHeight, maxH);
    chatInput.style.height = h + 'px';
    chatInput.style.overflowY = h >= maxH ? 'auto' : 'hidden';
}

if (chatInput) {
    chatInput.addEventListener('input', autoResizeInput);
    chatInput.addEventListener('paste', () => setTimeout(autoResizeInput, 10));
    chatInput.addEventListener('keydown', function(e) {
        if (e.key === 'Enter') {
            if (e.shiftKey) { setTimeout(autoResizeInput, 10); return; }
            e.preventDefault();
            if (!isGenerating && !isSending && chatInput.value.trim()) sendMessage();
        }
    });
    chatInput.addEventListener('focus', () => { inputWrapper.classList.add('input-focused'); setTimeout(() => scrollToBottom(true), 300); });
    chatInput.addEventListener('blur', () => inputWrapper.classList.remove('input-focused'));
}

function resetInput() {
    if (!chatInput) return;
    chatInput.value = '';
    chatInput.style.height = 'auto';
    chatInput.style.overflowY = 'hidden';
    chatInput.focus();
}

if (/iPhone|iPad|iPod/.test(navigator.userAgent) && window.visualViewport) {
    function fixPos() {
        const a = document.querySelector('.chat-input-area');
        if (a) { a.style.position='fixed'; a.style.bottom=`${window.innerHeight-window.visualViewport.height-window.visualViewport.offsetTop}px`; a.style.left='0'; a.style.right='0'; }
    }
    window.visualViewport.addEventListener('resize', fixPos);
    window.visualViewport.addEventListener('scroll', fixPos);
}

// ============================================================
// СКРОЛЛ (аудит п. 39): автоскролл только если пользователь у низа;
// кнопка возврата вниз. Время сообщений — в локальной таймзоне.
// ============================================================

var autoScroll = true;
var scrollBottomBtn = document.getElementById('scroll-bottom-btn');

function nearBottom() {
    if (!chatMessages) return true;
    return chatMessages.scrollHeight - chatMessages.scrollTop - chatMessages.clientHeight < 80;
}

if (chatMessages) {
    chatMessages.addEventListener('scroll', () => {
        autoScroll = nearBottom();
        if (scrollBottomBtn) scrollBottomBtn.style.display = autoScroll ? 'none' : 'flex';
    });
}

function scrollToBottom(force) {
    if (!chatMessages) return;
    if (force || autoScroll) chatMessages.scrollTop = chatMessages.scrollHeight;
}

function jumpToBottom() {
    autoScroll = true;
    if (chatMessages) chatMessages.scrollTo({ top: chatMessages.scrollHeight, behavior: 'smooth' });
    if (scrollBottomBtn) scrollBottomBtn.style.display = 'none';
}

function formatMessageTime(iso) {
    if (!iso) return '';
    // Серверные даты — UTC без суффикса; добавляем Z для корректной локали.
    const hasTz = /Z$|[+-]\d{2}:?\d{2}$/.test(iso);
    const d = new Date(hasTz ? iso : iso + 'Z');
    if (isNaN(d.getTime())) return '';
    const today = new Date();
    const sameDay = d.toDateString() === today.toDateString();
    const time = d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    return sameDay ? time : d.toLocaleDateString([], { day: '2-digit', month: '2-digit' }) + ' ' + time;
}

function fillMessageTimes(root) {
    (root || document).querySelectorAll('time.message-time[data-utc]').forEach(el => {
        el.textContent = formatMessageTime(el.dataset.utc);
        el.setAttribute('datetime', el.dataset.utc);
    });
}

// ============================================================
// ШАБЛОНЫ КНОПОК
// ============================================================

function buildUserActions(msgId) {
    return `
        <button class="msg-action-btn" onclick="copyMessage(${msgId})" title="${t('chat.copy')}" aria-label="${t('chat.copy_aria')}">${nfIcon('copy')}</button>
        <button class="msg-action-btn" onclick="editMessage(${msgId})" title="${t('chat.edit')}" aria-label="${t('chat.edit_aria')}">${nfIcon('edit')}</button>
        <button class="msg-action-btn msg-action-danger" onclick="deleteMessage(${msgId})" title="${t('common.delete')}" aria-label="${t('chat.delete_msg_aria')}">${nfIcon('trash')}</button>
    `;
}

function buildBotActions(msgId, canRegenerate) {
    // Кнопка «Перегенерировать» — только у последнего ответа бота:
    // эндпоинт пересоздаёт именно его (см. regenerate_message_id в шаблоне).
    const regen = canRegenerate === false ? '' : `
        <button class="msg-action-btn msg-action-regen" onclick="regenerateMessage()" title="${t('chat.regenerate')}" aria-label="${t('chat.regenerate_aria')}">${nfIcon('refresh')}</button>`;
    return `
        <button class="msg-action-btn" onclick="copyMessage(${msgId})" title="${t('chat.copy')}" aria-label="${t('chat.copy_aria')}">${nfIcon('copy')}</button>
        <button class="msg-action-btn" onclick="editMessage(${msgId})" title="${t('chat.edit')}" aria-label="${t('chat.edit_aria')}">${nfIcon('edit')}</button>
        <button class="msg-action-btn msg-action-danger" onclick="deleteMessage(${msgId})" title="${t('common.delete')}" aria-label="${t('chat.delete_msg_aria')}">${nfIcon('trash')}</button>${regen}
        <div class="rating-buttons">
            <button class="msg-action-btn rating-btn" onclick="rateMessage(${msgId},'like')" title="${t('chat.like')}" aria-label="${t('chat.like')}" aria-pressed="false">${nfIcon('thumbsUp')}</button>
            <span class="rating-value" id="rating-${msgId}"></span>
            <button class="msg-action-btn rating-btn" onclick="rateMessage(${msgId},'dislike')" title="${t('chat.dislike')}" aria-label="${t('chat.dislike')}" aria-pressed="false">${nfIcon('thumbsDown')}</button>
        </div>
    `;
}

// Регенерация пересоздаёт только последний ответ, поэтому после каждого
// хода оставляем кнопку лишь у последнего ответа бота (страница рендерится
// сервером так же — см. regenerate_message_id).
function syncRegenerateButtons() {
    const bots = chatMessages.querySelectorAll('.message-bot');
    // Как и серверный рендер: кнопка нужна только если в чате уже есть
    // реплики игрока (одиночное приветствие не регенерируется) и
    // последним сообщением идёт ответ бота.
    const hasUser = chatMessages.querySelector('.message-user') !== null;
    const all = chatMessages.querySelectorAll('.message:not(.message-system)');
    const lastIsBot = all.length > 0 && all[all.length - 1].classList.contains('message-bot');
    bots.forEach(function (bot, i) {
        const actions = bot.querySelector('.message-actions');
        if (!actions) return;
        const existing = actions.querySelector('.msg-action-regen');
        const isLast = i === bots.length - 1;
        const canRegen = isLast && hasUser && lastIsBot && bot.dataset.messageId !== 'temp-bot';
        if (canRegen && !existing) {
            const btn = document.createElement('button');
            btn.className = 'msg-action-btn msg-action-regen';
            btn.title = t('chat.regenerate');
            btn.setAttribute('aria-label', t('chat.regenerate_aria'));
            btn.onclick = regenerateMessage;
            btn.innerHTML = nfIcon('refresh');
            const danger = actions.querySelector('.msg-action-danger');
            if (danger) danger.after(btn); else actions.appendChild(btn);
        } else if (!canRegen && existing) {
            existing.remove();
        }
    });
}

function botAvatarHtml() {
    return CHARACTER_AVATAR_URL
        ? `<img src="${escapeAttribute(CHARACTER_AVATAR_URL)}" alt="" class="message-bot-avatar">`
        : `<div class="message-bot-avatar message-bot-avatar-placeholder">${escapeHtml((CHARACTER_NAME[0] || "?").toUpperCase())}</div>`;
}

// ============================================================
// СООБЩЕНИЯ
// ============================================================

function appendUserMessage(text) {
    const div = document.createElement('div');
    div.className = 'message message-user';
    div.dataset.messageId = 'temp-user';
    div.innerHTML = `<div class="message-bubble user-bubble"><div class="message-content"></div><div class="message-actions">${buildUserActions('temp-user')}</div><time class="message-time"></time></div>`;
    const content = div.querySelector('.message-content');
    content.textContent = text;
    content.dataset.raw = text;
    chatMessages.appendChild(div);
    scrollToBottom(true);
}

function showTypingIndicator() {
    hideTypingIndicator();
    const div = document.createElement('div');
    div.className = 'typing-indicator';
    div.id = 'typing-indicator';
    div.innerHTML = `
        ${botAvatarHtml()}
        <div class="typing-dots" aria-hidden="true">
            <div class="typing-dot"></div>
            <div class="typing-dot"></div>
            <div class="typing-dot"></div>
        </div>
        <span class="typing-name">${escapeHtml(t('js.typing', { name: CHARACTER_NAME }))}</span>
    `;
    chatMessages.appendChild(div);
    scrollToBottom();
}

function hideTypingIndicator() {
    const el = document.getElementById('typing-indicator');
    if (el) el.remove();
}

function appendBotMessageStart() {
    hideTypingIndicator();
    const div = document.createElement('div');
    div.className = 'message message-bot';
    div.id = 'streaming-message';
    div.dataset.messageId = 'temp-bot';
    div.innerHTML = `
        <div class="message-bot-header">
            ${botAvatarHtml()}
            <span class="message-bot-name">${escapeHtml(CHARACTER_NAME)}</span>
        </div>
        <div class="message-bot-body">
            <div class="message-content rendered-markdown" id="streaming-content"></div>
            <div class="message-actions" id="streaming-actions" style="display:none;">${buildBotActions('temp-bot')}</div>
            <time class="message-time"></time>
        </div>`;
    chatMessages.appendChild(div);
    scrollToBottom();
}

function appendSystemMessage(text, withRetry) {
    const div = document.createElement('div');
    div.className = 'message message-system';
    div.setAttribute('role', 'status');
    const span = document.createElement('span');
    span.className = 'system-message-text';
    span.textContent = text;
    div.appendChild(span);
    if (withRetry && ACTIVE_CHAT_ID) {
        const btn = document.createElement('button');
        btn.className = 'btn btn-sm btn-secondary system-retry-btn';
        btn.textContent = t('chat.retry');
        btn.onclick = () => { div.remove(); regenerateMessage(); };
        div.appendChild(btn);
    }
    chatMessages.appendChild(div);
    scrollToBottom();
}

// ============================================================
// ОТПРАВКА И СТРИМИНГ
// ============================================================

function sendMessage() {
    if (!ACTIVE_CHAT_ID || !chatInput) return;
    const text = chatInput.value.trim();
    if (!text || isGenerating || isSending) return;
    isSending = true;
    document.getElementById('send-btn').disabled = true;
    appendUserMessage(text);
    resetInput();

    fetch(`/chat/send/${ACTIVE_CHAT_ID}`, { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({message:text}) })
    .then(async r => { const d = await r.json(); if (!r.ok) throw new Error(d.error || t('js.send_error')); return d; })
    .then(data => {
        if (data.error) throw new Error(data.error);
        const t = document.querySelector('[data-message-id="temp-user"]');
        if (t) {
            t.dataset.messageId = data.message_id;
            const a = t.querySelector('.message-actions'); if (a) a.innerHTML = buildUserActions(data.message_id);
            const c = t.querySelector('.message-content'); if (c) c.id = `msg-content-${data.message_id}`;
            const tm = t.querySelector('time.message-time');
            if (tm && data.created_at) { tm.dataset.utc = data.created_at; tm.textContent = formatMessageTime(data.created_at); }
        }
        isSending = false;
        document.getElementById('send-btn').disabled = false;
        startGeneration();
    })
    .catch(err => {
        document.querySelector('[data-message-id="temp-user"]')?.remove();
        if (!chatInput.value) { chatInput.value = text; autoResizeInput(); }
        isSending = false;
        document.getElementById('send-btn').disabled = false;
        appendSystemMessage(t('js.error_prefix') + err.message);
    });
}

function startGeneration() {
    if (!ACTIVE_CHAT_ID) return;
    isGenerating = true;
    variantGroupCache = null;
    updateSendButton();
    showTypingIndicator();
    scrollToBottom(true);

    let rawText = '';
    const qi = document.getElementById('queue-indicator');

    eventSource = new EventSource(`/chat/generate/${ACTIVE_CHAT_ID}`);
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
    fetch(`/chat/messages/${ACTIVE_CHAT_ID}`)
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

function stopGeneration() { fetch(`/chat/cancel/${ACTIVE_CHAT_ID}`,{method:'POST'}); }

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

// ============================================================
// ДЕЙСТВИЯ С СООБЩЕНИЯМИ
// ============================================================

function messageRaw(el) {
    if (!el) return '';
    return el.dataset.raw !== undefined ? el.dataset.raw : (el.innerText || el.textContent || '');
}

function copyMessage(id) {
    const el = document.getElementById(`msg-content-${id}`) || document.querySelector(`[data-message-id="${id}"] .message-content`);
    if (el) {
        copyToClipboard(messageRaw(el));
        showToast(t('js.copied'), 'success');
    }
}

function editMessage(id) {
    const el = document.querySelector(`[data-message-id="${id}"] .message-content`);
    if (!el) return;
    showPrompt(t('js.edit_message'), messageRaw(el), { rows: 6 }).then(nw => {
        if (nw === null || !nw.trim()) return;
        const content = nw.trim();
        fetch(`/chat/message/${id}/edit`, {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({content})})
        .then(async r => { const d = await r.json(); if (!r.ok) throw new Error(d.error || t('common.error')); return d; })
        .then(d => {
            if (d.success) {
                const m = document.querySelector(`[data-message-id="${id}"]`);
                el.dataset.raw = content;
                if (m && m.classList.contains('message-bot')) el.innerHTML = renderMarkdown(content);
                else el.textContent = content;
                refreshSidebar();
                if (d.needs_regeneration) regenerateMessage();
            }
        })
        .catch(err => showToast(t('js.error_prefix') + err.message, 'error'));
    });
}

function deleteMessage(id) {
    showConfirm(t('js.delete_message_confirm'), { danger: true, confirmText: t('js.delete') }).then(ok => {
        if (!ok) return;
        fetch(`/chat/message/${id}/delete`,{method:'POST'})
        .then(r=>r.json()).then(d=>{
            if(d.success){ const el=document.querySelector(`[data-message-id="${id}"]`); if(el) el.remove(); refreshSidebar(); }
        });
    });
}

function regenerateMessage() {
    if (!ACTIVE_CHAT_ID || isGenerating || isSending) return;
    isSending = true;
    const sendBtn = document.getElementById('send-btn');
    if (sendBtn) sendBtn.disabled = true;
    fetch(`/chat/regenerate/${ACTIVE_CHAT_ID}`, {method:'POST'})
        .then(async r => { const d = await r.json(); if (!r.ok) throw new Error(d.error || t('common.error')); return d; })
        .then(d => {
            if (d.error) throw new Error(d.error);
            if (d.deleted_message_id) document.querySelector(`[data-message-id="${d.deleted_message_id}"]`)?.remove();
            isSending = false;
            if (sendBtn) sendBtn.disabled = false;
            startGeneration();
        })
        .catch(err => {
            isSending = false;
            if (sendBtn) sendBtn.disabled = false;
            appendSystemMessage(t('js.error_prefix') + err.message);
        });
}

function rateMessage(id,action) {
    const re=document.getElementById(`rating-${id}`);
    const cur=parseInt(re?.textContent||'0')||0;
    let na=action;
    if(action==='like'&&cur===1) na='reset';
    if(action==='dislike'&&cur===-1) na='reset';
    fetch(`/chat/message/${id}/rate`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({action:na})})
    .then(r=>r.json()).then(d=>{
        if(d.success){
            if(re) re.textContent=d.rating!==0?d.rating:'';
            const me=document.querySelector(`[data-message-id="${id}"]`);
            if(me){ const bs=me.querySelectorAll('.rating-btn'); if(bs.length>=2){
                bs[0].classList.toggle('rating-active',d.rating===1); bs[0].setAttribute('aria-pressed', d.rating===1?'true':'false');
                bs[1].classList.toggle('rating-active',d.rating===-1); bs[1].setAttribute('aria-pressed', d.rating===-1?'true':'false');
            }}
        }
    });
}

// ============================================================
// САЙДБАР
// ============================================================

function toggleSidebar() {
    const s=document.getElementById('chat-sidebar'), o=document.getElementById('sidebar-overlay');
    const open=s.classList.toggle('open');
    o.classList.toggle('open',open);
    document.body.classList.toggle('sidebar-open',open);
    const t=document.getElementById('sidebar-toggle');
    if (t) t.setAttribute('aria-expanded', open ? 'true' : 'false');
}

function createNewChat() {
    fetch(`/chat/create/${CHARACTER_ID}`,{method:'POST'}).then(r=>r.json()).then(d=>{
        if(d.success) window.location.href=`/chat/character/${CHARACTER_ID}?chat_id=${d.chat_id}`;
        else if (d.error) showToast(d.error, 'error');
    });
}

function deleteChat(id) {
    showConfirm(t('js.delete_chat_confirm'), { danger: true, confirmText: t('js.delete') }).then(ok => {
        if (!ok) return;
        fetch(`/chat/delete/${id}`,{method:'POST'}).then(r=>r.json()).then(d=>{
            if(d.success){ if(id===ACTIVE_CHAT_ID) window.location.href=`/chat/character/${CHARACTER_ID}`; else { const el=document.querySelector(`[data-chat-id="${id}"]`); if(el) el.remove(); }}
        });
    });
}

function renameChat(id) {
    const te=document.querySelector(`[data-chat-id="${id}"] .chat-title`);
    showPrompt(t('js.rename_chat'), te?te.textContent:'', { rows: 1 }).then(nw => {
        if(nw===null||!nw.trim()) return;
        fetch(`/chat/rename/${id}`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({title:nw.trim()})})
        .then(r=>r.json()).then(d=>{ if(d.success&&te) te.textContent=nw.trim(); });
    });
}

// Поиск с debounce и защитой от устаревших ответов (аудит п. 26).
var currentSearchQuery = '';
var searchAbort = null;
var searchSeq = 0;

function renderSidebarChats(chats) {
    const c=document.getElementById('sidebar-chats');
    if(!chats.length){ c.innerHTML='<div class="sidebar-empty">' + escapeHtml(t('js.nothing_found')) + '</div>'; return; }
    c.innerHTML=chats.map(ch=>`
        <div class="sidebar-chat-item ${ch.id===ACTIVE_CHAT_ID?'active':''}" data-chat-id="${ch.id}">
            <a href="/chat/character/${CHARACTER_ID}?chat_id=${ch.id}" class="sidebar-chat-link" ${ch.id===ACTIVE_CHAT_ID?'aria-current="page"':''}>
                <span class="chat-title">${escapeHtml(ch.title)}</span>
                <span class="chat-meta">${escapeHtml(tn('chat.messages_count', ch.message_count))}</span>
            </a>
            <div class="sidebar-chat-actions">
                <button class="btn-icon-tiny" title="${escapeAttribute(t('chat.rename'))}" aria-label="${escapeAttribute(t('chat.rename_aria'))}" onclick="event.preventDefault();renameChat(${ch.id})">${nfIcon('edit')}</button>
                <button class="btn-icon-tiny btn-danger-icon" title="${escapeAttribute(t('common.delete'))}" aria-label="${escapeAttribute(t('chat.delete_aria'))}" onclick="event.preventDefault();deleteChat(${ch.id})">${nfIcon('trash')}</button>
            </div>
        </div>`).join('');
}

var debouncedSearch = debounce(q => {
    if (searchAbort) searchAbort.abort();
    searchAbort = new AbortController();
    const seq = ++searchSeq;
    fetch(`/chat/search_chats/${CHARACTER_ID}?q=${encodeURIComponent(q)}`, { signal: searchAbort.signal })
        .then(r=>r.json())
        .then(chats=>{
            if (seq !== searchSeq || !Array.isArray(chats)) return; // устаревший ответ
            renderSidebarChats(chats);
        })
        .catch(err=>{ if (err.name !== 'AbortError') console.error(err); });
}, 250);

function searchChats(q) {
    currentSearchQuery = q;
    debouncedSearch(q);
}

// Обновление счётчиков/сортировки после событий в чате (аудит п. 26).
function refreshSidebar() { debouncedSearch(currentSearchQuery); }

// ============================================================
// ИНИТ
// ============================================================

fillMessageTimes();
scrollToBottom(true);
autoResizeInput();

document.addEventListener('keydown', e=>{ if(e.key==='Escape'){ const s=document.getElementById('chat-sidebar'); if(s&&s.classList.contains('open')) toggleSidebar(); }});

(function(){
    let sx=0,sy=0,ex=0;
    document.addEventListener('touchstart',e=>{sx=e.changedTouches[0].screenX;sy=e.changedTouches[0].screenY;},{passive:true});
    document.addEventListener('touchmove',e=>{ex=e.changedTouches[0].screenX;},{passive:true});
    document.addEventListener('touchend',e=>{
        const dx=ex-sx,dy=Math.abs(e.changedTouches[0].screenY-sy);
        if(Math.abs(dx)<50||dy>Math.abs(dx)) return;
        const s=document.getElementById('chat-sidebar');
        if(!s) return;
        if(dx>0&&sx<40&&!s.classList.contains('open')) toggleSidebar();
        if(dx<0&&s.classList.contains('open')) toggleSidebar();
        ex=0;
    },{passive:true});
})();

// ============================================================
// ВАРИАНТЫ ОТВЕТА (свайпы, план этап 5)
// Старые ответы не удаляются: POST /chat/message/<id>/variant делает
// выбранный вариант активным. В контекст модели попадает один активный.
// ============================================================

function ensureVariantSwitcher(botBody) {
    var switcher = botBody.querySelector('.variant-switcher');
    if (!switcher) {
        switcher = document.createElement('div');
        switcher.className = 'variant-switcher';
        botBody.insertBefore(switcher, botBody.firstChild);
        switcher.innerHTML =
            '<button type="button" class="variant-btn" data-direction="prev" title="' +
            escapeAttribute(t('chat.variant_prev')) + '" aria-label="' + escapeAttribute(t('chat.variant_prev')) + '">◀</button>' +
            '<span class="variant-counter" aria-live="polite"></span>' +
            '<button type="button" class="variant-btn" data-direction="next" title="' +
            escapeAttribute(t('chat.variant_next')) + '" aria-label="' + escapeAttribute(t('chat.variant_next')) + '">▶</button>';
    }
    return switcher;
}

function updateVariantSwitcher(messageId, variant) {
    if (!variant || !variant.count || variant.count < 2 || !messageId) return;
    var wrapper = document.querySelector(`[data-message-id="${messageId}"]`);
    if (!wrapper) return;
    var body = wrapper.querySelector('.message-bot-body');
    if (!body) return;
    var switcher = ensureVariantSwitcher(body);
    switcher.dataset.variantBase = variant.base_id;
    switcher.dataset.messageId = messageId;
    var counter = switcher.querySelector('.variant-counter');
    if (counter) counter.textContent = variant.index + '/' + variant.count;
    var prev = switcher.querySelector('[data-direction="prev"]');
    var next = switcher.querySelector('[data-direction="next"]');
    if (prev) prev.disabled = variant.index <= 1;
    if (next) next.disabled = variant.index >= variant.count;
}

async function switchVariant(messageId, direction) {
    if (!messageId || isGenerating || isSending) return;

    // Сервер ожидает id сообщения-варианта; группа приходит из
    // GET /chat/messages (вариант = id базы или variant_of = базы).
    // Текущую позицию берём из флага active, а не из подписи счётчика:
    // подпись могла не успеть обновиться, а порядок задаётся по id.
    variantGroupCache = null;
    var variants = await getVariantGroup(messageId);
    var currentItem = variants.find(function (item) { return item.active; });
    if (!currentItem) return;
    var targetIndex = currentItem.index + (direction === 'prev' ? -1 : 1);
    if (targetIndex < 1 || targetIndex > variants.length) return;
    var target = variants.find(function (item) { return item.index === targetIndex; });
    if (!target) return;

    fetch(`/chat/message/${target.message_id}/variant`, { method: 'POST' })
        .then(async function (r) { var d = await r.json(); if (!r.ok) throw new Error(d.error || t('common.error')); return d; })
        .then(function (data) {
            if (!data.success) return;
            var wrapper = document.querySelector(`[data-message-id="${messageId}"]`);
            if (!wrapper) return;
            var content = wrapper.querySelector('.message-content');
            if (content) {
                content.dataset.raw = data.content;
                content.innerHTML = renderMarkdown(data.content);
            }
            var rating = wrapper.querySelector(`[id="rating-${messageId}"]`);
            if (rating) rating.textContent = data.rating ? data.rating : '';
            var time = wrapper.querySelector('time.message-time');
            if (time && data.created_at) { time.dataset.utc = data.created_at; time.textContent = formatMessageTime(data.created_at); }
            updateVariantSwitcher(messageId, data.variant);
            showToast(t('js.variant_switched', { index: data.variant.index, count: data.variant.count }), 'info');
            refreshContextMeter();
        })
        .catch(function (err) { showToast(t('js.error_prefix') + err.message, 'error'); });
}

var variantGroupCache = null;
async function getVariantGroup(messageId) {
    // Группа вариантов собирается из полного списка сообщений:
    // варианты — те, у кого variant_of совпадает с базой, плюс сама база.
    var base = null;
    var switcher = document.querySelector(`[data-message-id="${messageId}"] .variant-switcher`);
    if (switcher) base = Number(switcher.dataset.variantBase) || null;
    if (!variantGroupCache || variantGroupCache.chatId !== ACTIVE_CHAT_ID) {
        variantGroupCache = { chatId: ACTIVE_CHAT_ID, messages: null };
    }
    if (!variantGroupCache.messages) {
        var r = await fetch(`/chat/messages/${ACTIVE_CHAT_ID}`);
        if (!r.ok) return [];
        variantGroupCache.messages = await r.json();
    }
    var messages = variantGroupCache.messages.filter(function (m) {
        return m.id === base || m.variant_of === base;
    });
    // Нумерация как на сервере — по id (он же «порядок в группе»), а не по
    // created_at: переключение переносит время варианта в «сейчас», но
    // позиции «◀ i/n ▶» должны оставаться стабильными.
    messages.sort(function (a, b) { return a.id - b.id; });
    return messages.map(function (m, i) { return { message_id: m.id, index: i + 1, active: m.active }; });
}

document.addEventListener('click', function (e) {
    var btn = e.target.closest('.variant-btn');
    if (!btn || btn.disabled) return;
    e.preventDefault();
    var switcher = btn.closest('.variant-switcher');
    var wrapper = btn.closest('[data-message-id]');
    if (!switcher || !wrapper) return;
    variantGroupCache = null;  // после переключения порядок мог измениться
    switchVariant(Number(wrapper.dataset.messageId), btn.dataset.direction);
});

// ============================================================
// ИНДИКАТОР КОНТЕКСТА (план этап 5)
// GET /chat/context/<id> считает занятое окно модели так же, как
// build_messages. Обновляем после каждого ответа и раз в минуту.
// ============================================================

var contextMeter = document.getElementById('context-meter');

function renderContextMeter(usage) {
    if (!contextMeter || !usage) return;
    // exact — фактические токены последней генерации по данным модели
    // (план, этап 5): без «≈» и с разбивкой в подсказке; иначе оценка.
    var exact = usage.exact || null;
    var percent = Math.max(0, Math.min(100, usage.percent || 0));
    var fill = contextMeter.querySelector('.context-meter-fill');
    var value = contextMeter.querySelector('.context-meter-value');
    if (fill) fill.style.width = percent + '%';
    if (value) {
        value.textContent = exact
            ? t('chat.context_value_exact', { used: exact.used, total: usage.context_size })
            : t('chat.context_value', { used: usage.used, total: usage.context_size });
    }
    var level = percent >= 90 ? 'danger' : (percent >= 70 ? 'warn' : 'ok');
    contextMeter.dataset.level = level;
    var title = exact
        ? t('chat.context_title_exact', { prompt: exact.prompt_tokens, completion: exact.completion_tokens })
        : t('chat.context_title');
    contextMeter.title = title + (level !== 'ok' ? ' — ' + t('chat.context_full') : '');
}

function refreshContextMeter() {
    if (!contextMeter || !ACTIVE_CHAT_ID) return;
    fetch(`/chat/context/${ACTIVE_CHAT_ID}`)
        .then(function (r) { return r.ok ? r.json() : Promise.reject(); })
        .then(renderContextMeter)
        .catch(function () {});
}

if (contextMeter) {
    refreshContextMeter();
    setInterval(refreshContextMeter, 60000);
}

// Кнопки регенерации на серверном рендере уже расставлены — вызов
// идемпотентен и ничего не меняет, пока не появится новый ответ.
syncRegenerateButtons();

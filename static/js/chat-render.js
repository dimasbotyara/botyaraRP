/* Рендер сообщений и их кнопок; общие элементы задаёт chat.js. */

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

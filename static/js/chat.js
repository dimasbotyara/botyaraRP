/* ============================================================
   CHAT.JS — связывает элементы страницы, действия и сайдбар чата.
   Транспорт, рендер сообщений и генерация вынесены в chat-api.js,
   chat-render.js и chat-generation.js и загружаются до этого файла.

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

    ChatApi.send(ACTIVE_CHAT_ID, text)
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
        ChatApi.editMessage(id, content)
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
        ChatApi.deleteMessage(id)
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
    ChatApi.regenerate(ACTIVE_CHAT_ID)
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
    ChatApi.rate(id, na)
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
    ChatApi.create(CHARACTER_ID).then(r=>r.json()).then(d=>{
        if(d.success) window.location.href=`/chat/character/${CHARACTER_ID}?chat_id=${d.chat_id}`;
        else if (d.error) showToast(d.error, 'error');
    });
}

function deleteChat(id) {
    showConfirm(t('js.delete_chat_confirm'), { danger: true, confirmText: t('js.delete') }).then(ok => {
        if (!ok) return;
        ChatApi.deleteChat(id).then(r=>r.json()).then(d=>{
            if(d.success){ if(id===ACTIVE_CHAT_ID) window.location.href=`/chat/character/${CHARACTER_ID}`; else { const el=document.querySelector(`[data-chat-id="${id}"]`); if(el) el.remove(); }}
        });
    });
}

function renameChat(id) {
    const te=document.querySelector(`[data-chat-id="${id}"] .chat-title`);
    showPrompt(t('js.rename_chat'), te?te.textContent:'', { rows: 1 }).then(nw => {
        if(nw===null||!nw.trim()) return;
        ChatApi.rename(id, nw.trim())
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
    ChatApi.search(CHARACTER_ID, q, searchAbort.signal)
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

    ChatApi.variant(target.message_id)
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
        var r = await ChatApi.messages(ACTIVE_CHAT_ID);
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
    ChatApi.context(ACTIVE_CHAT_ID)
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

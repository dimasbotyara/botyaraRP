/* ============================================================
   MAIN.JS — Глобальные утилиты
   ============================================================ */

// ===== Локализация (см. i18n.py; словарь приходит в window.I18N) =====
function t(key, params) {
    const dict = window.I18N || {};
    let text = dict[key];
    if (text === undefined) return key;
    if (params && typeof text === 'string') {
        Object.keys(params).forEach(function(name) {
            text = text.split('{' + name + '}').join(String(params[name]));
        });
    }
    return text;
}

// Формы множественного числа: ru — 3 формы (через |), en — 2.
function tn(key, n) {
    const dict = window.I18N || {};
    const raw = dict[key];
    if (raw === undefined) return key;
    if (typeof raw !== 'string' || raw.indexOf('|') === -1) return t(key, { n: n });
    const forms = raw.split('|');
    const abs = Math.abs(Number(n)) || 0;
    let index = 0;
    const lang = document.documentElement.lang || 'ru';
    if (lang.indexOf('ru') === 0) {
        if (abs % 10 === 1 && abs % 100 !== 11) index = 0;
        else if (abs % 10 >= 2 && abs % 10 <= 4 && (abs % 100 < 12 || abs % 100 > 14)) index = 1;
        else index = 2;
    } else {
        index = abs === 1 ? 0 : 1;
    }
    index = Math.min(index, forms.length - 1);
    return forms[index].split('{n}').join(String(n));
}

// Lucide SVG icons, served locally (see static/ICON-LICENSE.txt).
function nfIcon(name, size) {
    const cls = size ? `nf nf-${size}` : 'nf';
    return `<svg class="${cls}" aria-hidden="true" focusable="false"><use href="${ICONS_URL}#${name}"></use></svg>`;
}

// ===== Escape HTML (строковый, годится и для атрибутов) =====
function escapeHtml(text) {
    return String(text)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#39;');
}

function escapeAttribute(text) {
    return escapeHtml(text);
}

// ===== CSRF для всех изменяющих fetch-запросов (аудит п. 6) =====
(function() {
    const meta = document.querySelector('meta[name="csrf-token"]');
    const token = meta ? meta.getAttribute('content') : '';
    if (!token || !window.fetch) return;
    const origFetch = window.fetch.bind(window);
    window.fetch = function(input, init) {
        init = init || {};
        const isRequest = typeof Request !== 'undefined' && input instanceof Request;
        const method = (init.method || (isRequest ? input.method : 'GET')).toUpperCase();
        const url = typeof input === 'string' ? input : (isRequest ? input.url : String(input));
        const sameOrigin = url.startsWith('/') || url.startsWith(window.location.origin + '/');
        if (sameOrigin && ['POST', 'PUT', 'PATCH', 'DELETE'].indexOf(method) !== -1) {
            const headers = new Headers(init.headers || (isRequest ? input.headers : undefined));
            if (!headers.has('X-CSRFToken')) headers.set('X-CSRFToken', token);
            init = Object.assign({}, init, { headers: headers });
        }
        return origFetch(input, init);
    };
})();

// ===== Debounce =====
function debounce(func, wait) {
    let timeout;
    return function(...args) {
        clearTimeout(timeout);
        timeout = setTimeout(() => func(...args), wait);
    };
}

// ===== Тема =====
(function() {
    const html = document.documentElement;
    if (!html.getAttribute('data-theme')) {
        html.setAttribute('data-theme', 'dark');
    }
})();

// Цвет адресной строки мобильного браузера берётся из активной темы (--bg-mantle).
function syncThemeColor() {
    const meta = document.querySelector('meta[name="theme-color"]');
    if (!meta) return;
    const computed = getComputedStyle(document.documentElement)
        .getPropertyValue('--bg-mantle')
        .trim();
    if (computed) {
        meta.setAttribute('content', computed);
    }
}
syncThemeColor();

// ===== Копирование =====
function copyToClipboard(text) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(text).catch(() => fallbackCopy(text));
    } else {
        fallbackCopy(text);
    }
}

function fallbackCopy(text) {
    const ta = document.createElement('textarea');
    ta.value = text;
    ta.style.position = 'fixed';
    ta.style.left = '-9999px';
    document.body.appendChild(ta);
    ta.select();
    try { document.execCommand('copy'); } catch (e) {}
    document.body.removeChild(ta);
}

// ===== Markdown (аудит п. 36 и 38) =====
// Безопасный строковый рендерер: сначала экранирование HTML, затем
// ограниченное форматирование. Поддерживает **жирный**, *курсив*,
// ~~зачёркнутый~~, `код`, ```блоки кода```, списки и ссылки http(s).
// Без lookbehind — работает и в старых браузерах. Переносы строк
// превращаются в <br> ровно один раз; контейнер .rendered-markdown
// использует white-space: normal (не pre-wrap), чтобы не двоить.
function renderMarkdown(text) {
    if (!text) return '';
    const BLOCK = '\u0000B';
    const INLINE = '\u0000I';
    const codeBlocks = [];
    const inlineCodes = [];

    // 1. Выносим fenced-блоки кода до экранирования остального текста
    let src = String(text).replace(/```[^\n`]*\n?([\s\S]*?)```/g, function(m, code) {
        codeBlocks.push('<pre class="md-code-block"><code>' + escapeHtml(code.replace(/\n$/, '')) + '</code></pre>');
        return BLOCK + (codeBlocks.length - 1) + '\u0000';
    });

    // 2. Экранируем всё остальное
    let html = escapeHtml(src);

    // 3. Инлайн-код (содержимое уже экранировано)
    html = html.replace(/`([^`\n]+)`/g, function(m, code) {
        inlineCodes.push('<code class="md-code">' + code + '</code>');
        return INLINE + (inlineCodes.length - 1) + '\u0000';
    });

    // 4. Ссылки: только http(s) и локальные пути; никаких javascript:
    html = html.replace(/\[([^\]\n]+)\]\(([^)\s]+)\)/g, function(m, label, url) {
        if (/^(https?:\/\/|\/(?!\/))/i.test(url)) {
            return '<a href="' + url + '" target="_blank" rel="noopener noreferrer">' + label + '</a>';
        }
        return label;
    });

    // 5. Выделения (без lookbehind)
    html = html.replace(/\*\*\*([^*]+)\*\*\*/g, '<strong><em>$1</em></strong>');
    html = html.replace(/___([^_]+)___/g, '<strong><em>$1</em></strong>');
    html = html.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
    html = html.replace(/__([^_]+)__/g, '<strong>$1</strong>');
    html = html.replace(/(^|[^*])\*([^*\n]+)\*(?!\*)/g, '$1<em>$2</em>');
    html = html.replace(/(^|[^\w_])_([^_\n]+)_(?![\w_])/g, '$1<em>$2</em>');
    html = html.replace(/~~([^~]+)~~/g, '<del>$1</del>');

    // 6. Построчная сборка: списки и блоки кода — блочные элементы,
    //    обычные строки склеиваются через <br> (единственный способ
    //    переноса — аудит п. 36).
    const lines = html.split('\n');
    const out = [];
    let paragraph = [];
    let listType = null;

    function flushParagraph() {
        if (paragraph.length) {
            out.push(paragraph.join('<br>'));
            paragraph = [];
        }
    }
    function closeList() {
        if (listType) {
            out.push(listType === 'ul' ? '</ul>' : '</ol>');
            listType = null;
        }
    }

    for (let i = 0; i < lines.length; i++) {
        const line = lines[i];
        const blockMatch = /^\u0000B(\d+)\u0000$/.exec(line.trim());
        const ul = /^\s*[-*]\s+(.+)$/.exec(line);
        const ol = /^\s*\d+[.)]\s+(.+)$/.exec(line);

        if (blockMatch) {
            flushParagraph();
            closeList();
            out.push(codeBlocks[Number(blockMatch[1])]);
        } else if (ul || ol) {
            flushParagraph();
            const want = ul ? 'ul' : 'ol';
            if (listType !== want) {
                closeList();
                out.push(want === 'ul' ? '<ul class="md-list">' : '<ol class="md-list">');
                listType = want;
            }
            out.push('<li>' + (ul ? ul[1] : ol[1]) + '</li>');
        } else {
            closeList();
            paragraph.push(line);
        }
    }
    flushParagraph();
    closeList();

    html = out.join('');

    // 7. Возвращаем код на место
    html = html.replace(/\u0000I(\d+)\u0000/g, function(m, i) { return inlineCodes[Number(i)]; });
    html = html.replace(/\u0000B(\d+)\u0000/g, function(m, i) { return codeBlocks[Number(i)]; });
    return html;
}

// ===== Сохранение ника на страницах входа/регистрации =====
(function initAuthUsernamePersistence() {
    if (typeof sessionStorage === 'undefined') return;
    const STORAGE_KEY = 'botyararp_auth_username';
    try {
        if (document.querySelector('.nav-logout-form')) {
            sessionStorage.removeItem(STORAGE_KEY);
            return;
        }
        const usernameInput = document.querySelector('.auth-form #username');
        if (!usernameInput) return;

        if (!usernameInput.value) {
            const saved = sessionStorage.getItem(STORAGE_KEY);
            if (saved) usernameInput.value = saved;
        } else {
            sessionStorage.setItem(STORAGE_KEY, usernameInput.value);
        }

        const sync = () => {
            try {
                if (usernameInput.value) sessionStorage.setItem(STORAGE_KEY, usernameInput.value);
                else sessionStorage.removeItem(STORAGE_KEY);
            } catch (e) {}
        };

        usernameInput.addEventListener('input', sync);
        usernameInput.addEventListener('change', sync);
        document.querySelectorAll('.auth-language-link, .auth-switch a').forEach(link => {
            link.addEventListener('click', sync);
        });
    } catch (e) {}
})();

// ===== Flash автоудаление + рендер markdown на серверных страницах =====
document.addEventListener('DOMContentLoaded', function() {
    document.querySelectorAll('.flash').forEach(flash => {
        setTimeout(() => {
            flash.style.transition = 'opacity 0.4s ease, transform 0.4s ease';
            flash.style.opacity = '0';
            flash.style.transform = 'translateY(-10px)';
            setTimeout(() => flash.remove(), 400);
        }, 4000);
    });

    document.querySelectorAll('.rendered-markdown').forEach(el => {
        const raw = el.dataset.raw !== undefined ? el.dataset.raw : el.textContent;
        el.dataset.raw = raw;
        el.innerHTML = renderMarkdown(raw);
    });
});

// ============================================================
// ДИАЛОГИ (аудит п. 42): нативный <dialog> вместо prompt/confirm/alert.
// Фокус-ловушка и Esc обеспечиваются showModal(), кнопки доступны
// с клавиатуры, оформление совпадает с темой приложения.
// ============================================================

function appDialog(options) {
    return new Promise(resolve => {
        const dlg = document.createElement('dialog');
        dlg.className = 'app-dialog' + (options.danger ? ' app-dialog-danger' : '');
        dlg.setAttribute('aria-labelledby', 'app-dialog-title');

        const title = document.createElement('div');
        title.className = 'app-dialog-title';
        title.id = 'app-dialog-title';
        title.textContent = options.title || t('js.confirm_title');
        dlg.appendChild(title);

        if (options.message) {
            const msg = document.createElement('div');
            msg.className = 'app-dialog-message';
            msg.textContent = options.message;
            dlg.appendChild(msg);
        }

        let input = null;
        if (options.withInput) {
            input = document.createElement('textarea');
            input.className = 'form-input app-dialog-input';
            input.rows = options.rows || 3;
            input.value = options.value || '';
            input.setAttribute('aria-label', options.title || t('js.message_title'));
            dlg.appendChild(input);
        }

        const actions = document.createElement('div');
        actions.className = 'app-dialog-actions';

        const cancelBtn = document.createElement('button');
        cancelBtn.type = 'button';
        cancelBtn.className = 'btn btn-secondary';
        cancelBtn.textContent = options.cancelText || t('js.cancel');

        const okBtn = document.createElement('button');
        okBtn.type = 'button';
        okBtn.className = 'btn ' + (options.danger ? 'btn-danger' : 'btn-primary');
        okBtn.textContent = options.confirmText || t('js.ok');

        if (!options.okOnly) actions.appendChild(cancelBtn);
        actions.appendChild(okBtn);
        dlg.appendChild(actions);

        let settled = false;
        function finish(result) {
            if (settled) return;
            settled = true;
            dlg.close();
            dlg.remove();
            resolve(result);
        }

        okBtn.addEventListener('click', () => finish(options.withInput ? input.value : true));
        cancelBtn.addEventListener('click', () => finish(options.withInput ? null : false));
        dlg.addEventListener('cancel', (e) => { e.preventDefault(); finish(options.withInput ? null : false); });
        if (options.withInput) {
            input.addEventListener('keydown', (e) => {
                if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {
                    e.preventDefault();
                    finish(input.value);
                }
            });
        }

        document.body.appendChild(dlg);
        dlg.showModal();
        if (input) { input.focus(); input.setSelectionRange(input.value.length, input.value.length); }
        else okBtn.focus();
    });
}

function showConfirm(message, opts) {
    opts = opts || {};
    return appDialog({
        title: opts.title || t('js.confirm_title'),
        message: message,
        danger: opts.danger,
        confirmText: opts.confirmText || t('js.confirm'),
    });
}

function showPrompt(message, value, opts) {
    opts = opts || {};
    return appDialog({
        title: message,
        withInput: true,
        value: value || '',
        rows: opts.rows || 3,
        confirmText: opts.confirmText || t('js.save'),
    });
}

function showAlert(message, opts) {
    opts = opts || {};
    return appDialog({
        title: opts.title || t('js.message_title'),
        message: message,
        okOnly: true,
        confirmText: t('js.ok'),
    });
}

// ============================================================
// TOAST УВЕДОМЛЕНИЯ
// ============================================================

(function initToastContainer() {
    if (!document.getElementById('toast-container')) {
        const container = document.createElement('div');
        container.id = 'toast-container';
        container.className = 'toast-container';
        document.body.appendChild(container);
    }
})();

function showToast(message, type = 'info', duration = 2500) {
    const container = document.getElementById('toast-container');
    if (!container) return;

    const icons = {
        success: '✓',
        error: '✕',
        info: 'ℹ',
    };

    const toast = document.createElement('div');
    toast.className = `toast toast-${type}`;
    toast.setAttribute('role', 'status');
    toast.innerHTML = `
        <span class="toast-icon" aria-hidden="true">${icons[type] || icons.info}</span>
        <span class="toast-text">${escapeHtml(message)}</span>
    `;

    container.appendChild(toast);

    setTimeout(() => {
        toast.classList.add('toast-fade-out');
        setTimeout(() => toast.remove(), 300);
    }, duration);
}

// ============================================================
// АДМИНИСТРАТОРЫ (кнопки в админке; сервер обновляет и БД, и admins.txt)
// ============================================================

function toggleAdmin(userId, username, makeAdmin) {
    const message = makeAdmin
        ? t('js.confirm_grant_admin', { user: username })
        : t('js.confirm_revoke_admin', { user: username });
    showConfirm(message, {
        danger: !makeAdmin,
        confirmText: makeAdmin ? t('admin.users.make_admin') : t('admin.users.revoke_admin'),
    }).then(ok => {
        if (!ok) return;
        fetch(`/admin/user/${userId}/admin`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ is_admin: makeAdmin }),
        })
        .then(async r => { const d = await r.json(); if (!r.ok) throw new Error(d.error || t('common.error')); return d; })
        .then(d => {
            if (d.success) {
                showToast(d.is_admin ? t('js.admin_granted') : t('js.admin_revoked'), 'success');
                setTimeout(() => location.reload(), 700);
            }
        })
        .catch(err => showToast(t('js.error_prefix') + err.message, 'error'));
    });
}

console.log('%c✨ botyaraRP loaded!', 'color: #cba6f7; font-size: 14px; font-weight: bold;');

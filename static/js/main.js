/* ============================================================
   MAIN.JS — Глобальные утилиты
   ============================================================ */

// ===== NERD FONT ИКОНКИ =====
// Символы из Nerd Font — гарантированно работают как текст

const NF = {
    home:       '󰋜',
    trophy:     '󰆥',
    settings:   '󰒓',
    crown:      '󰞍',
    logout:     '󰍃',
    copy:       '󰆏',
    edit:       '󰏫',
    trash:      '󰆴',
    refresh:    '󰑓',
    thumbsUp:   '󰍷',
    thumbsDown: '󰍸',
    send:       '󰒊',
    stop:       '󰓛',
    menu:       '󰍜',
    search:     '󰍉',
    sparkles:   '󰙴',
    eye:        '󰈈',
    eyeOff:     '󰈉',
    arrowLeft:  '󰁍',
    plus:       '󰐕',
    chat:       '󰍩',
    save:       '󰆓',
    camera:     '󰄀',
    close:      '󰅖',
};

// Хелпер: создаёт span с иконкой
function nfIcon(name, size) {
    const cls = size ? `nf nf-${size}` : 'nf';
    return `<span class="${cls}">${NF[name] || ''}</span>`;
}

// ===== Escape HTML =====
function escapeHtml(text) {
    const div = document.createElement('div');
    div.textContent = text;
    return div.innerHTML;
}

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

// ===== Markdown =====
function renderMarkdown(text) {
    if (!text) return '';
    let html = text
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;');
    html = html.replace(/\*\*\*(.+?)\*\*\*/g, '<strong><em>$1</em></strong>');
    html = html.replace(/___(.+?)___/g, '<strong><em>$1</em></strong>');
    html = html.replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>');
    html = html.replace(/__(.+?)__/g, '<strong>$1</strong>');
    html = html.replace(/(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)/g, '<em>$1</em>');
    html = html.replace(/(?<!_)_(?!_)(.+?)(?<!_)_(?!_)/g, '<em>$1</em>');
    html = html.replace(/\n/g, '<br>');
    return html;
}

// ===== Flash автоудаление =====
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
        el.innerHTML = renderMarkdown(el.textContent);
    });
});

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
    toast.innerHTML = `
        <span class="toast-icon">${icons[type] || icons.info}</span>
        <span class="toast-text">${escapeHtml(message)}</span>
    `;

    container.appendChild(toast);

    setTimeout(() => {
        toast.classList.add('toast-fade-out');
        setTimeout(() => toast.remove(), 300);
    }, duration);
}

console.log('%c✨ AI Roleplay loaded!', 'color: #cba6f7; font-size: 14px; font-weight: bold;');

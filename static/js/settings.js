/* ============================================================
   SETTINGS.JS — оверлей настроек поверх текущего экрана
   ============================================================

   Панель настроек живёт в base.html на всех страницах. Открытие:
   кнопка в навигации или прямой адрес /settings/ (?panel=settings).
   Закрытие: клик вне панели (по затемнённому фону), Esc, кнопка ✕.
   Фон под панелью размывается (см. .settings-overlay в settings.css).
*/

(function() {
    function overlayEl() { return document.getElementById('settings-overlay'); }

    function isOpen() {
        const el = overlayEl();
        return !!el && el.classList.contains('open');
    }

    let lastFocused = null;

    window.openSettingsPanel = function() {
        const el = overlayEl();
        if (!el) {
            // Страница без панели (например, гость) — обычный переход.
            window.location.href = '/settings/?panel=settings';
            return;
        }
        if (isOpen()) return;
        lastFocused = document.activeElement;
        el.classList.add('open');
        el.dataset.open = 'true';
        document.body.classList.add('settings-open');
        const toggle = document.getElementById('settings-toggle');
        if (toggle) toggle.setAttribute('aria-expanded', 'true');
        const panel = document.getElementById('settings-panel');
        if (panel) panel.focus({ preventScroll: true });
    };

    // Убираем ?panel=settings из адресной строки, чтобы F5 не открывал
    // панель заново, а ссылку можно было скопировать без мусора.
    function clearPanelQuery() {
        try {
            const url = new URL(window.location.href);
            if (url.searchParams.has('panel')) {
                url.searchParams.delete('panel');
                window.history.replaceState({}, '', url.pathname + url.search + url.hash);
            }
        } catch (e) { /* не критично */ }
    }

    window.closeSettingsPanel = function() {
        const el = overlayEl();
        if (!el) return;
        el.classList.remove('open');
        el.dataset.open = 'false';
        document.body.classList.remove('settings-open');
        const toggle = document.getElementById('settings-toggle');
        if (toggle) toggle.setAttribute('aria-expanded', 'false');
        clearPanelQuery();
        if (lastFocused && typeof lastFocused.focus === 'function') {
            lastFocused.focus({ preventScroll: true });
        }
    };

    window.isSettingsPanelOpen = isOpen;

    // Кнопка ✕ и клик по затемнённому фону (data-settings-close).
    document.addEventListener('click', function(e) {
        if (e.target.closest('[data-settings-close]')) {
            window.closeSettingsPanel();
        }
    });

    document.addEventListener('keydown', function(e) {
        if (!isOpen() || document.querySelector('dialog[open]')) return;
        if (e.key === 'Tab') {
            const panel = document.getElementById('settings-panel');
            if (!panel) return;
            const focusable = Array.from(panel.querySelectorAll(
                'a[href], button:not([disabled]), input:not([disabled]):not([type=hidden]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'
            )).filter(el => el.getClientRects().length && getComputedStyle(el).visibility !== 'hidden');
            if (!focusable.length) { e.preventDefault(); panel.focus(); return; }
            // Tab останавливается лишь на выбранной радиокнопке в группе.
            const tabbable = focusable.filter(el => {
                if (el.type !== 'radio' || !el.name) return true;
                const group = focusable.filter(other => other.type === 'radio' && other.name === el.name && other.form === el.form);
                return el === (group.find(other => other.checked) || group[0]);
            });
            const first = tabbable[0];
            const last = tabbable[tabbable.length - 1];
            if (e.shiftKey && (document.activeElement === first || document.activeElement === panel || !panel.contains(document.activeElement))) {
                e.preventDefault(); last.focus();
            } else if (!e.shiftKey && (document.activeElement === last || !panel.contains(document.activeElement))) {
                e.preventDefault(); first.focus();
            }
        }
        if (e.key === 'Escape') {
            e.preventDefault();
            window.closeSettingsPanel();
        }
    });

    // Прямой переход на /settings/: панель уже в DOM с классом open —
    // подготавливаем прокрутку тела и фокус для клавиатуры.
    document.addEventListener('DOMContentLoaded', function() {
        const el = overlayEl();
        if (el && el.dataset.open === 'true') {
            document.body.classList.add('settings-open');
            lastFocused = document.getElementById('settings-toggle');
            if (lastFocused) lastFocused.setAttribute('aria-expanded', 'true');
            const panel = document.getElementById('settings-panel');
            if (panel) panel.focus({ preventScroll: true });
        }
    });
})();

// ============================================================
// АВТОСОХРАНЕНИЕ НАСТРОЕК (AJAX; CSRF-заголовок добавляет main.js)
// ============================================================

let saveTimeouts = {};

function saveSetting(field, value) {
    fetch('/settings/update', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ field: field, value: value })
    })
        .then(function(r) { return r.json(); })
        .then(function(data) {
            if (!data.success) {
                showToast(data.error || t('settings.save_error'), 'error');
                return;
            }
            if (field === 'theme') {
                document.documentElement.setAttribute('data-theme', value);
                syncThemeColor();
            }
            if (field === 'accent_color') {
                document.documentElement.style.setProperty('--accent', 'var(--accent-' + value + ')');
                document.documentElement.style.setProperty('--accent-rgb', 'var(--accent-' + value + '-rgb)');
            }
            if (field === 'language') {
                // Язык меняет весь текст — перерисовываем страницу на
                // сервере, сохраняя открытую панель настроек.
                const url = new URL(window.location.href);
                url.searchParams.set('panel', 'settings');
                window.location.href = url.toString();
            }
        })
        .catch(function() {
            showToast(t('settings.save_error'), 'error');
        });
}

function debounceSave(field, value) {
    if (saveTimeouts[field]) clearTimeout(saveTimeouts[field]);
    saveTimeouts[field] = setTimeout(function() { saveSetting(field, value); }, 500);
}

// ============================================================
// УДАЛЕНИЕ АККАУНТА (PLAN.md, пункт 4)
// Сервер проверяет пароль и логин; здесь — понятный порядок действий:
// заполненные поля → подтверждение в диалоге → запрос → переход на вход.
// ============================================================

function deleteAccount() {
    const usernameInput = document.getElementById('settings-delete-username');
    const passwordInput = document.getElementById('settings-delete-password');
    const button = document.getElementById('settings-delete-btn');
    if (!usernameInput || !passwordInput || !button) return;

    const username = usernameInput.value.trim();
    const password = passwordInput.value;
    if (!username || !password) {
        showToast(t('settings.delete_missing_fields'), 'error');
        (username ? passwordInput : usernameInput).focus();
        return;
    }

    showConfirm(t('settings.delete_confirm_message'), {
        title: t('settings.delete_confirm_title'),
        danger: true,
        confirmText: t('settings.delete_confirm_button'),
    }).then(function(confirmed) {
        if (!confirmed) return;
        button.disabled = true;
        fetch('/account/delete', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ confirm_username: username, password: password })
        })
            .then(function(r) {
                return r.json().catch(function() { return {}; }).then(function(data) {
                    return { ok: r.ok, data: data };
                });
            })
            .then(function(result) {
                if (result.ok && result.data.success) {
                    window.location.href = result.data.redirect || '/auth/login';
                    return;
                }
                passwordInput.value = '';
                showToast(result.data.error || t('settings.save_error'), 'error');
                button.disabled = false;
            })
            .catch(function() {
                button.disabled = false;
                showToast(t('settings.save_error'), 'error');
            });
    });
}

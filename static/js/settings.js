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
        if (e.key === 'Escape' && isOpen()) {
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

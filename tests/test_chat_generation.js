/* Тесты chat-generation.js в изолированном vm-контексте (без браузера).
 * Проверяем, что updateSendButton() подставляет реальный URL спрайта
 * иконок, а не литерал "${ICONS_URL}".
 * Запуск: node tests/test_chat_generation.js
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const source = fs.readFileSync(
    path.join(__dirname, '..', 'static', 'js', 'chat-generation.js'), 'utf8');

function makeElement(id) {
    return {
        id,
        innerHTML: '',
        title: '',
        onclick: null,
        disabled: false,
        style: {},
        dataset: {},
        attributes: {},
        classList: {
            _set: new Set(),
            add(name) { this._set.add(name); },
            remove(name) { this._set.delete(name); },
            contains(name) { return this._set.has(name); },
        },
        setAttribute(name, value) { this.attributes[name] = value; },
        getAttribute(name) { return this.attributes[name] ?? null; },
    };
}

const sendBtn = makeElement('send-btn');
const sendIcon = makeElement('send-icon');
const elements = {
    'send-btn': sendBtn,
    'send-icon': sendIcon,
    'queue-indicator': makeElement('queue-indicator'),
};

const sandbox = {
    document: {
        getElementById: id => elements[id] || null,
        querySelector: () => null,
        querySelectorAll: () => [],
        createElement: () => makeElement('created'),
        addEventListener() {},
    },
    window: { location: { origin: 'http://localhost' } },
    navigator: { userAgent: 'node-test' },
    ICONS_URL: '/static/icons.svg',
    isGenerating: false,
    // В браузере sendMessage() определяет chat.js (загружается после);
    // в песочнице достаточно заглушки.
    sendMessage() {},
    ChatApi: { cancel() {}, messages() {} },
    t: key => key,
    console,
};

vm.runInNewContext(source, sandbox, { filename: 'chat-generation.js' });

assert.equal(typeof sandbox.updateSendButton, 'function', 'updateSendButton должна быть определена');

sandbox.isGenerating = true;
sandbox.updateSendButton();
assert.equal(sendIcon.innerHTML, '<use href="/static/icons.svg#stop"></use>');
assert.equal(sendBtn.onclick, sandbox.stopGeneration);
assert.ok(sendBtn.classList.contains('stop-btn'), 'класс stop-btn включается на генерации');
assert.equal(sendBtn.title, 'chat.stop');

sandbox.isGenerating = false;
sandbox.updateSendButton();
assert.equal(sendIcon.innerHTML, '<use href="/static/icons.svg#send"></use>');
assert.equal(sendBtn.onclick, sandbox.sendMessage);
assert.ok(!sendBtn.classList.contains('stop-btn'), 'класс stop-btn снимается после генерации');
assert.equal(sendBtn.title, 'chat.send');

// Никаких «сырых» литералов ${...} в разметке иконки.
assert.ok(!sendIcon.innerHTML.includes('${'), 'ICONS_URL подставлен, а не оставлен литералом');

console.log('chat-generation tests: ok');

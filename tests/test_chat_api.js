// Проверяем контракты транспорта без браузера и без сетевых запросов.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const calls = [];
const response = { ok: true };
const sandbox = {
    fetch: (url, options) => { calls.push({ url, options }); return response; },
    EventSource: class { constructor(url) { this.url = url; } },
};
vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../static/js/chat-api.js'), 'utf8'), sandbox);
const api = sandbox.ChatApi;
const signal = {};
const cases = [
    ['send', [4, 'привет'], '/chat/send/4', { message: 'привет' }],
    ['cancel', [4], '/chat/cancel/4'],
    ['editMessage', [7, 'новый'], '/chat/message/7/edit', { content: 'новый' }],
    ['deleteMessage', [7], '/chat/message/7/delete'],
    ['regenerate', [4], '/chat/regenerate/4'],
    ['rate', [7, 'like'], '/chat/message/7/rate', { action: 'like' }],
    ['create', [2], '/chat/create/2'],
    ['deleteChat', [4], '/chat/delete/4'],
    ['rename', [4, 'title'], '/chat/rename/4', { title: 'title' }],
    ['variant', [7], '/chat/message/7/variant'],
];
for (const [name, args, url, body] of cases) {
    assert.equal(api[name](...args), response);
    const call = calls.pop();
    assert.equal(call.url, url);
    assert.equal(call.options.method, 'POST');
    if (body) {
        assert.equal(call.options.headers['Content-Type'], 'application/json');
        assert.deepEqual(JSON.parse(call.options.body), body);
    } else {
        assert.equal(call.options.body, undefined);
    }
}
assert.equal(api.messages(4), response);
assert.equal(calls.pop().url, '/chat/messages/4');
assert.equal(api.context(4), response);
assert.equal(calls.pop().url, '/chat/context/4');
assert.equal(api.search(2, 'a & б', signal), response);
const search = calls.pop();
assert.equal(search.url, '/chat/search_chats/2?q=a%20%26%20%D0%B1');
assert.equal(search.options.signal, signal);
assert.equal(api.generate(4).url, '/chat/generate/4');
console.log('Chat API contracts OK');

/* Транспорт чата: те же URL, payload и Response, что и до выделения. */
var ChatApi = (function () {
    function post(url, body) {
        var options = { method: 'POST' };
        if (body !== undefined) {
            options.headers = { 'Content-Type': 'application/json' };
            options.body = JSON.stringify(body);
        }
        return fetch(url, options);
    }
    return {
        send: (id, text) => post(`/chat/send/${id}`, { message: text }),
        generate: id => new EventSource(`/chat/generate/${id}`),
        messages: id => fetch(`/chat/messages/${id}`),
        cancel: id => post(`/chat/cancel/${id}`),
        editMessage: (id, content) => post(`/chat/message/${id}/edit`, { content }),
        deleteMessage: id => post(`/chat/message/${id}/delete`),
        regenerate: id => post(`/chat/regenerate/${id}`),
        rate: (id, action) => post(`/chat/message/${id}/rate`, { action }),
        create: id => post(`/chat/create/${id}`),
        deleteChat: id => post(`/chat/delete/${id}`),
        rename: (id, title) => post(`/chat/rename/${id}`, { title }),
        search: (id, q, signal) => fetch(`/chat/search_chats/${id}?q=${encodeURIComponent(q)}`, { signal }),
        variant: id => post(`/chat/message/${id}/variant`),
        context: id => fetch(`/chat/context/${id}`),
    };
})();

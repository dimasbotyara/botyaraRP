"""Заглушка LM Studio для ручной проверки приложения без модели.

Запуск: python tests/fake_lm_studio.py [порт]
Отдаёт /v1/models и потоковый /v1/chat/completions (SSE), как OpenAI API.
"""
import json
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

REPLY = (
    'Привет! Я **демо-персонаж** на заглушке LM Studio. '
    'Вот пример кода:\n\n```python\nprint("привет")\n```\n\n'
    '- раз\n- два\n\nСсылка: [документация](https://lmstudio.ai). '
    'Замените заглушку настоящим сервером LM Studio в настройках админки.'
)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path == '/v1/models':
            body = json.dumps({'data': [{'id': 'demo-model'}]}).encode()
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_error(404)

    def do_POST(self):
        length = int(self.headers.get('Content-Length', 0))
        payload = json.loads(self.rfile.read(length) or b'{}')
        if self.path != '/v1/chat/completions':
            self.send_error(404)
            return

        if not payload.get('stream'):
            text = 'Демо-название' if payload.get('max_tokens', 100) <= 20 else REPLY
            body = json.dumps({'choices': [{'message': {'content': text}}]}).encode()
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream')
        self.send_header('Cache-Control', 'no-cache')
        self.end_headers()
        try:
            for i in range(0, len(REPLY), 12):
                chunk = {'choices': [{'delta': {'content': REPLY[i:i + 12]}}]}
                self.wfile.write(f'data: {json.dumps(chunk, ensure_ascii=False)}\n\n'.encode())
                self.wfile.flush()
                # 0.1с на кусок: ответ идёт ~2.5с — удобно проверять
                # отмену генерации в e2e без гонок с завершением.
                time.sleep(0.1)
            # Финальный чанк usage (план, этап 5): приложение просит его
            # stream_options.include_usage и показывает точные токены.
            if (payload.get('stream_options') or {}).get('include_usage'):
                prompt_chars = sum(
                    len(str(m.get('content', ''))) for m in payload.get('messages', []))
                usage_chunk = {
                    'choices': [],
                    'usage': {
                        'prompt_tokens': max(1, prompt_chars // 4),
                        'completion_tokens': max(1, len(REPLY) // 4),
                        'total_tokens': max(1, prompt_chars // 4) + max(1, len(REPLY) // 4),
                    },
                }
                self.wfile.write(
                    f'data: {json.dumps(usage_chunk, ensure_ascii=False)}\n\n'.encode())
                self.wfile.flush()
            self.wfile.write(b'data: [DONE]\n\n')
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass


if __name__ == '__main__':
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 12345
    print(f'Fake LM Studio on 127.0.0.1:{port}')
    ThreadingHTTPServer(('127.0.0.1', port), Handler).serve_forever()

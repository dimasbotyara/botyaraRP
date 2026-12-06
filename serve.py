"""Production-запуск через waitress (аудит п. 7 и 21).

Рекомендуется один процесс с пулом потоков. Очередь генерации с п. 21
общая для нескольких процессов (SQLite-файл instance/queue.db), так что
параллелизм и отмена работают и между воркерами на одной машине; но
лимитер попыток входа и фоновые vision-задачи живут в памяти процесса,
поэтому масштабирование потоками (THREADS) остаётся предпочтительным.

Использование:
    python serve.py            # HOST/PORT/THREADS из окружения или .env
"""
import logging
import os

from waitress import serve

from app import create_app
from config import Config

if __name__ == '__main__':
    app = create_app()
    host = os.environ.get('HOST', Config.HOST)
    port = int(os.environ.get('PORT', Config.PORT))
    threads = int(os.environ.get('THREADS', '8'))
    logging.getLogger(__name__).info(
        'Запускаю botyaraRP: http://%s:%s (рабочих потоков: %s)', host, port, threads
    )
    # send_bytes=1: не буферизовать мелкие куски SSE — стрим должен
    # доходить до клиента сразу, а не одним пакетом в конце.
    serve(app, host=host, port=port, threads=threads, send_bytes=1)

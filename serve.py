"""Production-запуск через waitress (аудит п. 7 и 21).

Один процесс с пулом потоков: очередь генерации живёт в памяти процесса,
поэтому несколько воркеров/процессов запускать нельзя — параллелизм и
отмена перестанут быть общими. Масштабирование — через внешнюю очередь
(отдельная задача аудита, п. 21).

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
    logging.getLogger(__name__).info('Запуск waitress на %s:%s (threads=%s, 1 процесс)', host, port, threads)
    # send_bytes=1: не буферизовать мелкие куски SSE — стрим должен
    # доходить до клиента сразу, а не одним пакетом в конце.
    serve(app, host=host, port=port, threads=threads, send_bytes=1)

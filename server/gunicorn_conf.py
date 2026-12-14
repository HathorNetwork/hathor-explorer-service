"""gunicorn settings, see https://docs.gunicorn.org/en/stable/settings.html"""

import os
from typing import Any

from prometheus_client import multiprocess

from server import metrics

bind = "0.0.0.0:" + os.environ.get("PORT", "8954")

# The requests wait for the fullnode, Redis or S3 most of the time, so threads are enough.
worker_class = "gthread"
workers = int(os.environ.get("GUNICORN_WORKERS", "2"))
threads = int(os.environ.get("GUNICORN_THREADS", "32"))

# A worker accepts only what it can run now. With the default of 1000 connections, one
# worker could queue requests behind slow ones while the other has free threads.
# An idle connection would take the place of a request, so there is no keep-alive.
worker_connections = threads
keepalive = 0

# Share the memory of the imported code between the workers
preload_app = True

# A leak is not expected. This only limits the damage of one.
max_requests = int(os.environ.get("GUNICORN_MAX_REQUESTS", "100000"))
max_requests_jitter = max_requests // 10

# No limit here, because the highest that gunicorn accepts is 8190 bytes and the
# `hex_tx` of a large transaction is longer. The nginx in front limits it to 16 KB.
limit_request_line = 0

# The default is a disk path, and a slow disk would block the worker heartbeat
worker_tmp_dir = "/dev/shm"

# The socket of `gunicornc`, which nothing uses here
control_socket_disable = True


def post_worker_init(_worker: Any) -> None:
    metrics.WORKER_STARTS.inc()
    metrics.THREADS.set(threads)


def child_exit(_server: Any, worker: Any) -> None:
    multiprocess.mark_process_dead(worker.pid)

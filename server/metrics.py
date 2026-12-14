from typing import Iterable, Tuple

from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)
from prometheus_client.multiprocess import MultiProcessCollector

REQUESTS = Counter(
    "explorer_service_requests_total",
    "Requests by function and status. Cache hits do not reach this process.",
    ["function", "status"],
)
DURATION = Histogram(
    "explorer_service_request_duration_seconds",
    "Time to run the handler",
    ["function"],
    buckets=(0.01, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 15, 30),
)
IN_PROGRESS = Gauge(
    "explorer_service_requests_in_progress",
    "Requests that are using a thread now",
    multiprocess_mode="livesum",
)
THREADS = Gauge(
    "explorer_service_threads",
    "Threads available to run requests",
    multiprocess_mode="livesum",
)
WORKER_STARTS = Counter(
    "explorer_service_worker_starts_total", "Worker processes started"
)


def render() -> Tuple[bytes, Iterable[Tuple[str, str]]]:
    """The metrics of all the workers, in the Prometheus text format"""
    registry = CollectorRegistry()
    MultiProcessCollector(registry)
    return generate_latest(registry), [("Content-Type", CONTENT_TYPE_LATEST)]

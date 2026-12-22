"""Lightweight in-process request metrics and health/monitoring snapshots."""

import time
from collections import defaultdict
from threading import Lock

from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware


class Metrics:
    def __init__(self) -> None:
        self.started_at = time.time()
        self.total = 0
        self.errors = 0
        self.total_duration_ms = 0.0
        self.by_status: dict[str, int] = defaultdict(int)
        self.by_path: dict[str, int] = defaultdict(int)
        self._lock = Lock()

    def record(self, method: str, path: str, status: int, duration_ms: float) -> None:
        with self._lock:
            self.total += 1
            self.total_duration_ms += duration_ms
            self.by_status[str(status)] += 1
            if status >= 400:
                self.errors += 1

            # Only API routes are tracked, and the map is bounded so random
            # 404 paths cannot grow memory indefinitely.
            if path.startswith('/api/'):
                key = f'{method} {path}'
                if key in self.by_path or len(self.by_path) < 50:
                    self.by_path[key] += 1

    def snapshot(self) -> dict:
        with self._lock:
            uptime = max(0.0, time.time() - self.started_at)
            return {
                'uptimeSeconds': round(uptime, 1),
                'requests': self.total,
                'failedRequests': self.errors,
                'averageDurationMs': round(self.total_duration_ms / self.total, 2) if self.total else 0,
                'byStatus': dict(sorted(self.by_status.items())),
                'byPath': dict(sorted(self.by_path.items())),
            }

    def reset(self) -> None:
        with self._lock:
            self.started_at = time.time()
            self.total = 0
            self.errors = 0
            self.total_duration_ms = 0.0
            self.by_status.clear()
            self.by_path.clear()


metrics = Metrics()


class MetricsMiddleware(BaseHTTPMiddleware):
    """Record status codes and durations without storing request bodies."""

    async def dispatch(self, request: Request, call_next):
        started = time.perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            return response
        finally:
            duration_ms = (time.perf_counter() - started) * 1000
            metrics.record(request.method, request.url.path, status, duration_ms)

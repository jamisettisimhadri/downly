"""Small in-process sliding-window rate limiter for the Downly API."""

import hashlib
import logging
import os
import threading
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request, Response

logger = logging.getLogger('downly.rate_limit')


def _int_env(name: str, default: int) -> int:
    try:
        return max(0, int(os.getenv(name, str(default))))
    except ValueError:
        return default


class RateLimiter:
    """Track requests per client IP and scope (info vs download)."""

    def __init__(self) -> None:
        self.window_seconds = _int_env('RATE_LIMIT_WINDOW_SECONDS', 60)
        self.info_limit = _int_env('RATE_LIMIT_INFO_PER_MINUTE', 30)
        self.download_limit = _int_env('RATE_LIMIT_DOWNLOADS_PER_MINUTE', 5)
        self.trust_proxy_headers = os.getenv(
            'TRUST_PROXY_HEADERS', 'false'
        ).strip().lower() in {'1', 'true', 'yes', 'on'}

        self._hits: dict[tuple[str, str], deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()
        self.rejections = 0

    def client_ip(self, request: Request) -> str:
        """Use proxy headers only when the deployment explicitly trusts them."""
        if self.trust_proxy_headers:
            # Caddy sets X-Forwarded-For with the real client IP; nginx keeps
            # it when appending its own hop. Prefer that over X-Real-IP.
            forwarded = request.headers.get('x-forwarded-for', '').split(',')[0].strip()
            real_ip = request.headers.get('x-real-ip', '').strip()
            if forwarded:
                return forwarded
            if real_ip:
                return real_ip
        return request.client.host if request.client else 'unknown'

    def check(self, request: Request, scope: str, limit: int) -> dict:
        result = {
            'limit': limit,
            'remaining': limit,
            'reset': self.window_seconds,
            'limited': False,
        }
        if limit <= 0 or self.window_seconds <= 0:
            return result

        key = (scope, self.client_ip(request))
        now = time.monotonic()
        cutoff = now - self.window_seconds

        with self._lock:
            hits = self._hits[key]
            while hits and hits[0] <= cutoff:
                hits.popleft()

            remaining = max(0, limit - len(hits))
            reset = max(1, int((hits[0] + self.window_seconds) - now)) if hits else self.window_seconds
            result.update({'remaining': remaining, 'reset': reset})

            if len(hits) >= limit:
                self.rejections += 1
                result['limited'] = True
                retry_after = max(1, int(hits[0] + self.window_seconds - now) + 1)
                result['retry_after'] = retry_after
                client_hash = hashlib.sha256(key[1].encode('utf-8')).hexdigest()[:8]
                logger.warning(
                    'rate_limit_exceeded scope=%s client_hash=%s limit=%s retry_after=%s',
                    scope,
                    client_hash,
                    limit,
                    retry_after,
                )
                noun = 'video lookups' if scope == 'info' else 'downloads'
                raise HTTPException(
                    status_code=429,
                    detail=f'Too many {noun}. Please wait {retry_after} seconds and try again.',
                    headers={
                        'Retry-After': str(retry_after),
                        'X-RateLimit-Limit': str(limit),
                        'X-RateLimit-Remaining': '0',
                        'X-RateLimit-Reset': str(retry_after),
                    },
                )

            hits.append(now)
            result['remaining'] = max(0, limit - len(hits))

            # Bound memory if a client sends many unique identities.
            if len(self._hits) > 1000:
                stale_cutoff = now - self.window_seconds
                stale = [k for k, q in self._hits.items() if not q or q[-1] <= stale_cutoff]
                for stale_key in stale[:len(self._hits) - 1000]:
                    self._hits.pop(stale_key, None)

        return result

    def snapshot(self) -> dict:
        with self._lock:
            return {
                'windowSeconds': self.window_seconds,
                'infoLimit': self.info_limit,
                'downloadLimit': self.download_limit,
                'trackedClients': len(self._hits),
                'rejections': self.rejections,
            }

    def reset(self) -> None:
        """Clear all counters. Useful for tests and configuration reloads."""
        with self._lock:
            self._hits.clear()
            self.rejections = 0


limiter = RateLimiter()


def _apply_headers(response: Response, result: dict) -> None:
    response.headers['X-RateLimit-Limit'] = str(result['limit'])
    response.headers['X-RateLimit-Remaining'] = str(result['remaining'])
    response.headers['X-RateLimit-Reset'] = str(result['reset'])


def limit_info(request: Request, response: Response) -> None:
    result = limiter.check(request, 'info', limiter.info_limit)
    _apply_headers(response, result)


def limit_download(request: Request, response: Response) -> None:
    result = limiter.check(request, 'download', limiter.download_limit)
    _apply_headers(response, result)

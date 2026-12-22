"""Short-lived download tokens for browser-native file delivery.

Tokens map to files inside the configured download directory only.
They expire automatically and are removed after cleanup.
"""

import os
import secrets
import threading
import time

from services import common

_TOKENS: dict[str, dict] = {}
_LOCK = threading.Lock()
DEFAULT_TTL_SECONDS = int(os.getenv('DOWNLOAD_TOKEN_TTL_SECONDS', '600'))


def _now() -> float:
    return time.time()


def _inside_download_dir(path: str) -> bool:
    base = os.path.abspath(common.DOWNLOAD_DIR)
    target = os.path.abspath(path)
    return target == base or target.startswith(base + os.sep)


def _prune_locked(now: float) -> None:
    expired = [token for token, entry in _TOKENS.items() if entry['expiresAt'] <= now]
    for token in expired:
        _TOKENS.pop(token, None)


def create(path: str, file_name: str, media_type: str, size: int, ttl_seconds: int | None = None) -> dict:
    """Register a downloadable file and return a short-lived token."""
    normalized = os.path.abspath(path)
    if not _inside_download_dir(normalized):
        raise ValueError('Download path is outside the configured download directory.')
    if not os.path.isfile(normalized):
        raise ValueError('Download file does not exist.')

    ttl = max(30, int(ttl_seconds or DEFAULT_TTL_SECONDS))
    now = _now()
    token = secrets.token_urlsafe(24)
    entry = {
        'token': token,
        'path': normalized,
        'fileName': file_name,
        'mediaType': media_type,
        'size': size,
        'createdAt': now,
        'expiresAt': now + ttl,
    }
    with _LOCK:
        _prune_locked(now)
        _TOKENS[token] = entry
    return dict(entry)


def get(token: str) -> dict | None:
    """Return a valid token entry or None."""
    if not token or len(token) > 128:
        return None
    now = _now()
    with _LOCK:
        _prune_locked(now)
        entry = _TOKENS.get(token)
        if not entry:
            return None
        if not _inside_download_dir(entry['path']) or not os.path.isfile(entry['path']):
            _TOKENS.pop(token, None)
            return None
        return dict(entry)


def snapshot() -> dict:
    now = _now()
    with _LOCK:
        _prune_locked(now)
        return {'activeTokens': len(_TOKENS)}


def reset() -> None:
    with _LOCK:
        _TOKENS.clear()

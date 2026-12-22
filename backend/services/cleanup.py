"""Retention and storage cleanup for files created by download jobs."""

import logging
import os
import shutil
import threading
import time

from . import common

logger = logging.getLogger('downly')

_ACTIVE_FILES: set[str] = set()
_ACTIVE_LOCK = threading.Lock()
_STOP_EVENT: threading.Event | None = None
_WORKER_LOCK = threading.Lock()
_NOOP_STOP = lambda: None
_LAST_STATS: dict = {
    'lastRun': None,
    'removed': 0,
    'freedBytes': 0,
    'remainingBytes': 0,
}


def mark_active(path: str) -> None:
    """Protect a file while it is being streamed to a client."""
    with _ACTIVE_LOCK:
        _ACTIVE_FILES.add(os.path.abspath(path))


def unmark_active(path: str) -> None:
    with _ACTIVE_LOCK:
        _ACTIVE_FILES.discard(os.path.abspath(path))


def _is_active(path: str) -> bool:
    normalized = os.path.abspath(path)
    with _ACTIVE_LOCK:
        return any(
            active == normalized or active.startswith(normalized + os.sep)
            for active in _ACTIVE_FILES
        )


def _path_size(path: str) -> int:
    if os.path.isfile(path):
        try:
            return os.path.getsize(path)
        except OSError:
            return 0
    total = 0
    for root, _dirs, names in os.walk(path):
        for name in names:
            try:
                total += os.path.getsize(os.path.join(root, name))
            except OSError:
                continue
    return total


def _is_inside_download_dir(path: str) -> bool:
    base = os.path.abspath(common.DOWNLOAD_DIR)
    target = os.path.abspath(path)
    return target.startswith(base + os.sep)


def _delete(path: str) -> bool:
    if not _is_inside_download_dir(path):
        logger.warning('Skipped cleanup for path outside download directory: %s', os.path.basename(path))
        return False
    try:
        if os.path.isdir(path) and not os.path.islink(path):
            shutil.rmtree(path)
        else:
            os.remove(path)
        return True
    except OSError as error:
        logger.warning('Could not remove %s: %s', os.path.basename(path), error)
        return False


def _float_env(name: str, default: float) -> float:
    try:
        return max(0.0, float(os.getenv(name, str(default))))
    except ValueError:
        return default


def cleanup_old_downloads(ttl_hours: float | None = None, max_mb: float | None = None) -> dict:
    """Delete expired download folders and optionally enforce a size cap.

    Active files currently being streamed are skipped. The function never
    raises for individual file failures so a cleanup problem cannot break a
    download request.
    """
    folder = common.ensure_download_dir()
    ttl_hours = _float_env('DOWNLOAD_TTL_HOURS', 24) if ttl_hours is None else ttl_hours
    max_mb = _float_env('DOWNLOAD_MAX_MB', 1024) if max_mb is None else max_mb
    ttl_seconds = max(0.0, ttl_hours) * 3600
    max_bytes = max(0.0, max_mb) * 1024 * 1024
    now = time.time()

    entries = []
    for name in os.listdir(folder):
        if name == '.gitkeep':
            continue
        path = os.path.join(folder, name)
        try:
            stat = os.stat(path)
        except OSError:
            continue
        entries.append({
            'path': path,
            'mtime': stat.st_mtime,
            'size': _path_size(path),
            'isDir': os.path.isdir(path) and not os.path.islink(path),
        })
    entries.sort(key=lambda item: item['mtime'])

    removed = 0
    freed = 0
    for entry in entries:
        if now - entry['mtime'] < ttl_seconds or _is_active(entry['path']):
            continue
        if _delete(entry['path']):
            removed += 1
            freed += entry['size']
            entry['deleted'] = True

    if max_bytes > 0:
        remaining = _directory_size(folder)
        for entry in entries:
            if remaining <= max_bytes:
                break
            if entry.get('deleted') or _is_active(entry['path']):
                continue
            if _delete(entry['path']):
                removed += 1
                freed += entry['size']
                remaining -= entry['size']
                entry['deleted'] = True

    stats = {
        'lastRun': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
        'removed': removed,
        'freedBytes': freed,
        'remainingBytes': _directory_size(folder),
    }
    with _ACTIVE_LOCK:
        _LAST_STATS.clear()
        _LAST_STATS.update(stats)

    if removed:
        logger.info('Cleaned %s old download file(s), freed %s bytes', removed, freed)
    return stats


def _directory_size(folder: str) -> int:
    total = 0
    for name in os.listdir(folder):
        if name == '.gitkeep':
            continue
        total += _path_size(os.path.join(folder, name))
    return total


def start_background_cleanup(interval_seconds: int | None = None) -> callable:
    """Start a periodic cleanup thread and return a stop callback."""
    if os.getenv('ENABLE_BACKGROUND_CLEANUP', 'true').strip().lower() in {'0', 'false', 'no', 'off'}:
        return _NOOP_STOP

    try:
        interval = max(60, int(interval_seconds or os.getenv('CLEANUP_INTERVAL_SECONDS', '3600')))
    except ValueError:
        interval = 3600

    global _STOP_EVENT
    with _WORKER_LOCK:
        if _STOP_EVENT is not None and not _STOP_EVENT.is_set():
            return _STOP_EVENT.set

        stop_event = threading.Event()
        _STOP_EVENT = stop_event

    def run():
        while not stop_event.wait(interval):
            try:
                cleanup_old_downloads()
            except Exception:
                logger.exception('Scheduled download cleanup failed')

    thread = threading.Thread(target=run, name='downly-cleanup', daemon=True)
    thread.start()
    return stop_event.set


def snapshot() -> dict:
    with _ACTIVE_LOCK:
        return dict(_LAST_STATS)

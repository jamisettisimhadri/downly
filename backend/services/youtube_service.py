import config  # noqa: F401  Loads backend/.env for local development.
import logging
import os
import re
import shutil
import threading
import time
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime
from urllib.parse import parse_qs, urlparse

import yt_dlp

from errors import ServiceError

from .common import (
    detect_content_type,
    ensure_download_dir,
    ffmpeg_binary,
    find_downloaded_file,
    format_duration,
    format_views,
    normalize_audio_bitrate,
    normalize_url,
    require_ffmpeg,
    safe_filename,
)

logger = logging.getLogger('downly')

# Supported player clients for yt-dlp 2026.12.x. Batches are intentionally
# short: trying many clients increases the chance of a server-side challenge.
PLAYER_CLIENT_BATCHES = (
    ('web_embedded', 'mweb', 'tv', 'android', 'ios', 'web_safari'),
    ('tv_samsung', 'web', 'mweb', 'tv'),
    ('visionos', 'tv_simply'),
)
PLAYER_CLIENTS = PLAYER_CLIENT_BATCHES[0]

_UNAVAILABLE_MARKERS = (
    'unavailable',
    'this video has been removed',
    'this video does not exist',
    'not available in your country',
    'video deleted',
)
_AUTH_MARKERS = (
    'age-verification',
    'age verification',
    'age-restricted',
    'age restricted',
    'sign in to verify your age',
    'login required',
    'private video',
    'this video is private',
    'members-only',
)
_DRM_MARKERS = ('drm protected', 'drm-protected')
_BOT_MARKERS = (
    'sign in to confirm',
    'not a bot',
    'bot check',
    'bot verification',
    'verify you are human',
    'unusual traffic',
    'sign in to verify',
)
_RATE_LIMIT_MARKERS = ('http error 429', '429 too many requests', 'too many requests')
_FORBIDDEN_MARKERS = ('http error 403', '403 forbidden', 'access denied', 'permission denied')
_TIMEOUT_MARKERS = ('timed out', 'timeout', 'temporarily unavailable', 'connection reset')
_NETWORK_MARKERS = (
    'connection failed',
    'connection refused',
    'unable to resolve',
    'failed to resolve',
    'name resolution',
    'network is unreachable',
    'ssl',
    'http error 5',
    '500 internal',
    '502 bad',
    '503 service',
    '504 gateway',
)
_UNSUPPORTED_FORMAT_MARKERS = (
    'requested format is not available',
    'unsupported format',
    'no video formats found',
    'no audio formats found',
)

# Process-wide throttling and concurrency guards for YouTube requests.
_REQUEST_LOCK = threading.Lock()
_LAST_REQUEST_MONOTONIC = 0.0
_SEMAPHORE_LOCK = threading.Lock()
_SEMAPHORE = None
_SEMAPHORE_LIMIT = 0

# Request-scoped progress/cancellation hooks travel with asyncio.to_thread()
# without changing the public get_info(url) / download(...) signatures.
_REQUEST_HOOKS: ContextVar[tuple] = ContextVar('downly_youtube_hooks', default=(None, None))


@contextmanager
def request_context(progress_hook=None, cancel_event=None):
    """Attach progress/cancellation hooks to the current request context."""
    token = _REQUEST_HOOKS.set((progress_hook, cancel_event))
    try:
        yield
    finally:
        _REQUEST_HOOKS.reset(token)


def _request_hooks():
    return _REQUEST_HOOKS.get()


def _int_env(name: str, default: int, minimum: int = 1, maximum: int = 60) -> int:
    try:
        return min(maximum, max(minimum, int(os.getenv(name, str(default)))))
    except ValueError:
        return default


def _float_env(name: str, default: float, minimum: float = 0.0, maximum: float = 30.0) -> float:
    try:
        return min(maximum, max(minimum, float(os.getenv(name, str(default)))))
    except ValueError:
        return default


def _throttle(cancel_event=None):
    """Keep a minimum gap between outgoing YouTube requests."""
    global _LAST_REQUEST_MONOTONIC
    delay = _float_env('YOUTUBE_REQUEST_DELAY', 1.0)
    if delay <= 0:
        _check_cancelled(cancel_event)
        return
    with _REQUEST_LOCK:
        wait = _LAST_REQUEST_MONOTONIC + delay - time.monotonic()
        if wait > 0:
            if cancel_event is not None:
                cancel_event.wait(wait)
            else:
                time.sleep(wait)
        _check_cancelled(cancel_event)
        _LAST_REQUEST_MONOTONIC = time.monotonic()


@contextmanager
def _download_slot():
    """Bound simultaneous YouTube downloads with a configurable semaphore."""
    global _SEMAPHORE, _SEMAPHORE_LIMIT
    limit = _int_env('YOUTUBE_MAX_CONCURRENT_DOWNLOADS', 2, maximum=8)
    with _SEMAPHORE_LOCK:
        if _SEMAPHORE is None or _SEMAPHORE_LIMIT != limit:
            _SEMAPHORE = threading.BoundedSemaphore(limit)
            _SEMAPHORE_LIMIT = limit
        semaphore = _SEMAPHORE
    with semaphore:
        yield


def _backoff_seconds(attempt: int) -> float:
    base = _float_env('YOUTUBE_RETRY_BACKOFF', 2.0, maximum=10.0)
    return min(10.0, base * (2 ** attempt))


def _check_cancelled(cancel_event):
    if cancel_event is not None and cancel_event.is_set():
        raise ServiceError('Download cancelled.', 'YouTube download cancelled by client')


def _is_playlist_url(url):
    return urlparse(normalize_url(url)).path.rstrip('/') == '/playlist'


def _height_from(quality):
    match = re.search(r'(\d{3,4})p', quality or '')
    return int(match.group(1)) if match else None


def _bitrate_from(quality):
    return str(normalize_audio_bitrate(quality))


def _classify_error(detail):
    """Map a sanitized yt-dlp error line to an accurate public message."""
    text = (detail or '').lower()
    if 'download cancelled' in text:
        return ServiceError('Download cancelled.', f'YouTube cancellation: {detail}')
    if any(marker in text for marker in _RATE_LIMIT_MARKERS):
        return ServiceError(
            'YouTube is rate-limiting this server right now. Wait a few minutes and try again.',
            f'YouTube HTTP 429: {detail}',
        )
    if any(marker in text for marker in _TIMEOUT_MARKERS + _NETWORK_MARKERS):
        return ServiceError(
            'Network connection failed.',
            f'YouTube network failure: {detail}',
        )
    if any(marker in text for marker in _AUTH_MARKERS):
        return ServiceError(
            'This video requires authentication.',
            f'YouTube authentication required: {detail}',
        )
    if any(marker in text for marker in _UNAVAILABLE_MARKERS):
        return ServiceError(
            'This video is unavailable.',
            f'YouTube video unavailable: {detail}',
        )
    if any(marker in text for marker in _DRM_MARKERS):
        return ServiceError(
            'This YouTube video is DRM-protected and cannot be downloaded.',
            f'YouTube DRM protection: {detail}',
        )
    if any(marker in text for marker in _UNSUPPORTED_FORMAT_MARKERS):
        return ServiceError(
            'This YouTube video has no downloadable format in the requested quality. Try another quality or format.',
            f'YouTube unsupported format: {detail}',
        )
    if any(marker in text for marker in _BOT_MARKERS + _FORBIDDEN_MARKERS):
        return ServiceError(
            'YouTube temporarily restricted downloads. Please try again later.',
            f'YouTube bot check / HTTP 403: {detail}',
        )
    return ServiceError(
        'YouTube temporarily restricted downloads. Please try again later.',
        f'YouTube metadata lookup failed: {detail}',
    )


def _cookie_options():
    """Use only an explicitly supplied application cookies.txt file.

    Browser profiles (including Chrome) are never read or extracted.
    """
    explicit = os.getenv('YOUTUBE_COOKIES_FILE')
    if not explicit:
        return {}
    if os.path.isfile(explicit):
        return {'cookiefile': explicit}
    logger.warning('Configured YouTube cookie file was not found')
    return {}


def _js_runtime_options():
    """Enable available JavaScript runtimes needed for modern yt-dlp."""
    configured = os.getenv('YOUTUBE_JS_RUNTIMES', 'deno,node')
    supported = {'deno', 'node', 'bun', 'quickjs'}
    names = [
        name.strip().lower()
        for name in configured.split(',')
        if name.strip().lower() in supported
    ] or ['deno', 'node']
    return {'js_runtimes': {name: {} for name in names}}


def _base_options(clients=None, playlist=False):
    options = {
        'quiet': True,
        'no_warnings': True,
        'noprogress': True,
        'noplaylist': not playlist,
        'socket_timeout': _int_env('YOUTUBE_SOCKET_TIMEOUT', 12),
        'retries': _int_env('YOUTUBE_MAX_RETRIES', 2, minimum=0, maximum=4),
        'extractor_retries': 0,
    }
    if playlist:
        # Public playlist links download/preview the first available public item,
        # matching the single-file download flow of the application.
        options['playlistend'] = _int_env('YOUTUBE_PLAYLIST_LIMIT', 1)
    proxy = os.getenv('YOUTUBE_PROXY')
    if proxy:
        options['proxy'] = proxy

    options.update(_js_runtime_options())
    options.update(_cookie_options())

    if clients:
        options['extractor_args'] = {'youtube': {'player_client': list(clients)}}
    return options


def _extract(url):
    """Return (info, options) using a bounded number of player-client batches."""
    _progress_hook, cancel_event = _request_hooks()
    url = normalize_url(url)
    playlist = _is_playlist_url(url)
    errors = []
    max_attempts = min(
        len(PLAYER_CLIENT_BATCHES),
        1 + _int_env('YOUTUBE_MAX_RETRIES', 2, minimum=0, maximum=4),
    )
    bot_attempts = 0

    for index, clients in enumerate(PLAYER_CLIENT_BATCHES[:max_attempts]):
        _check_cancelled(cancel_event)
        options = _base_options(clients, playlist=playlist)
        label = ','.join(clients)
        _throttle(cancel_event)
        try:
            with yt_dlp.YoutubeDL(options) as ydl:
                info = ydl.extract_info(url, download=False)
            if not info:
                errors.append(f'{label}: no metadata returned')
                continue
            if info.get('_type') == 'playlist':
                entries = [entry for entry in (info.get('entries') or []) if entry]
                if not entries:
                    raise ServiceError('This video is unavailable.', 'YouTube playlist has no public items')
                info = entries[0]
            return info, options
        except ServiceError:
            raise
        except Exception as error:
            first_line = str(error).splitlines()[0] if str(error) else 'unknown error'
            errors.append(first_line)
            logger.warning('YouTube client batch %s failed: %s', label, first_line)
            lowered = first_line.lower()
            fatal = (
                _UNAVAILABLE_MARKERS + _AUTH_MARKERS + _DRM_MARKERS + _UNSUPPORTED_FORMAT_MARKERS
            )
            transient = _RATE_LIMIT_MARKERS + _TIMEOUT_MARKERS + _NETWORK_MARKERS
            if any(marker in lowered for marker in fatal):
                raise _classify_error(first_line) from error
            if any(marker in lowered for marker in _BOT_MARKERS + _FORBIDDEN_MARKERS):
                # Try one alternate client batch, then stop rather than loop forever.
                bot_attempts += 1
                if bot_attempts >= 2:
                    raise _classify_error(first_line) from error
            elif not any(marker in lowered for marker in transient):
                raise _classify_error(first_line) from error
            if index + 1 < max_attempts:
                wait = _backoff_seconds(index)
                if cancel_event is not None:
                    cancel_event.wait(wait)
                else:
                    time.sleep(wait)
                _check_cancelled(cancel_event)

    raise _classify_error(errors[0] if errors else 'unknown error')


def _detect_content_type(url, info, formats):
    if '/shorts/' in normalize_url(url).lower():
        return 'YouTube Shorts'
    width = info.get('width')
    height = info.get('height')
    if not (width and height):
        for item in formats:
            if item.get('width') and item.get('height'):
                width, height = item['width'], item['height']
                break
    duration = info.get('duration') or 0
    if width and height and height > width and 0 < duration <= 60:
        return 'YouTube Shorts'
    return detect_content_type(url, 'youtube')


def get_info(url, cancel_event=None):
    url = normalize_url(url)
    if cancel_event is not None:
        with request_context(cancel_event=cancel_event):
            info, _options = _extract(url)
    else:
        info, _options = _extract(url)

    formats = info.get('formats') or []
    heights = sorted(
        {
            item.get('height') for item in formats
            if item.get('height') and item.get('vcodec') != 'none'
        },
        reverse=True,
    )
    supported = [height for height in heights if height in (360, 480, 720, 1080)]
    if not supported and heights:
        supported = [heights[0]]

    notes = {1080: 'Full HD', 720: 'HD', 480: 'SD', 360: 'Data saver'}
    qualities = [
        {'label': f'{height}p', 'size': '—', 'note': notes.get(height, 'Available')}
        for height in supported
    ]

    bitrates = set()
    for item in formats:
        if item.get('vcodec') != 'none':
            continue
        abr = item.get('abr')
        if abr is None or abr == '':
            continue
        try:
            value = int(float(abr))
        except (TypeError, ValueError):
            continue
        if value > 0:
            bitrates.add(value)
    bitrates = sorted(bitrates, reverse=True)
    preferred = [rate for rate in (320, 192, 128) if rate in bitrates]
    if not preferred:
        preferred = bitrates[:3]
    audio_bitrates = [
        {'label': f'{rate} kbps', 'size': '—', 'note': 'Audio'}
        for rate in preferred
    ]

    upload_date = info.get('upload_date')
    published = ''
    if upload_date and len(upload_date) == 8:
        published = datetime.strptime(upload_date, '%Y%m%d').strftime('%b %Y')

    return {
        'id': info.get('id') or uuid.uuid4().hex[:12],
        'platform': 'youtube',
        'platformLabel': 'YouTube',
        'type': _detect_content_type(url, info, formats),
        'title': info.get('title') or 'Untitled YouTube video',
        'author': info.get('channel') or info.get('uploader') or 'Unknown channel',
        'duration': format_duration(info.get('duration')),
        'durationSeconds': int(info.get('duration') or 0),
        'views': format_views(info.get('view_count')),
        'published': published or 'Recently',
        'thumbnail': info.get('thumbnail'),
        'formats': ['mp4', 'mp3'],
        'qualities': qualities or [{'label': 'Best', 'size': '—', 'note': 'Source quality'}],
        'audioBitrates': audio_bitrates or [{'label': '192 kbps', 'size': '—', 'note': 'Audio'}],
    }


def _remove_job(folder):
    try:
        shutil.rmtree(folder, ignore_errors=True)
    except OSError:
        logger.warning('Could not remove temporary download folder')


def _make_progress_hook(progress_hook, cancel_event):
    if progress_hook is None and cancel_event is None:
        return None

    def hook(data):
        _check_cancelled(cancel_event)
        if progress_hook is None:
            return
        status = data.get('status')
        if status == 'downloading':
            total = data.get('total_bytes') or data.get('total_bytes_estimate') or 0
            downloaded = data.get('downloaded_bytes') or 0
            if total > 0:
                progress_hook(min(95, max(0, int(downloaded * 100 / total))))
        elif status == 'postprocessing':
            progress_hook(97)
        elif status == 'finished':
            progress_hook(99)

    return hook


def download(
    url,
    file_format='mp4',
    quality=None,
    title=None,
    progress_hook=None,
    cancel_event=None,
):
    context_progress, context_cancel = _request_hooks()
    if progress_hook is None:
        progress_hook = context_progress
    if cancel_event is None:
        cancel_event = context_cancel
    _check_cancelled(cancel_event)
    url = normalize_url(url)
    file_format = (file_format or 'mp4').lower()
    if file_format not in ('mp4', 'mp3'):
        raise ServiceError('Supported formats are mp4 and mp3.')

    with request_context(progress_hook=progress_hook, cancel_event=cancel_event):
        _info, working_options = _extract(url)
    _check_cancelled(cancel_event)

    folder = os.path.join(ensure_download_dir(), uuid.uuid4().hex)
    try:
        os.makedirs(folder, exist_ok=True)
        with _download_slot():
            _check_cancelled(cancel_event)
            _throttle(cancel_event)
            ffmpeg = ffmpeg_binary()
            options = dict(working_options)
            options.update({
                'outtmpl': os.path.join(folder, '%(id)s.%(ext)s'),
                'ffmpeg_location': ffmpeg,
            })
            hook = _make_progress_hook(progress_hook, cancel_event)
            if hook is not None:
                options['progress_hooks'] = [hook]

            if file_format == 'mp3':
                ffmpeg = require_ffmpeg()
                options['ffmpeg_location'] = ffmpeg
                options.update({
                    'format': 'bestaudio/best',
                    'postprocessors': [{
                        'key': 'FFmpegExtractAudio',
                        'preferredcodec': 'mp3',
                        'preferredquality': _bitrate_from(quality),
                    }],
                })
                extension = 'mp3'
            else:
                height = _height_from(quality)
                if ffmpeg:
                    selector = (
                        f'bestvideo[height<={height}]+bestaudio/best[height<={height}]/best[ext=mp4]/best'
                        if height else 'bestvideo+bestaudio/best[ext=mp4]/best'
                    )
                    options.update({'format': selector, 'merge_output_format': 'mp4'})
                else:
                    selector = (
                        f'best[height<={height}][ext=mp4]/best[height<={height}]/best'
                        if height else 'best[ext=mp4]/best'
                    )
                    options['format'] = selector
                extension = 'mp4'

            with yt_dlp.YoutubeDL(options) as ydl:
                ydl.download([url])
            _check_cancelled(cancel_event)
            source = find_downloaded_file(folder, extension)
            destination = os.path.join(folder, safe_filename(title or 'youtube-video', extension))
            if os.path.abspath(source) != os.path.abspath(destination):
                os.replace(source, destination)
            return destination
    except ServiceError:
        _remove_job(folder)
        raise
    except Exception as error:
        logger.exception('YouTube download failed')
        _remove_job(folder)
        raise _classify_error(str(error).splitlines()[0] if str(error) else 'download error') from error

import config  # noqa: F401  Loads backend/.env for local development.
import json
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
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlparse
from urllib.request import Request, urlopen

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
    'format not available',
    'unsupported format',
    'no supported formats found',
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


# Sanitization for server logs: never emit credentials, cookies, tokens or local paths.
_CREDENTIAL_URL_RE = re.compile(r'([a-zA-Z][a-zA-Z0-9+.-]*://)[^/\s:@]+:[^/\s@]+@')
_SECRET_HEADER_RE = re.compile(
    r'(?i)\b(cookie|set-cookie|authorization|proxy-authorization)\s*[:=]\s*[^\r\n]+'
)
_SECRET_QUERY_RE = re.compile(
    r'(?i)\b(access_token|api_key|key|visitor_data|po_token|sig|token)=[A-Za-z0-9._~%+-]+'
)
_LOCAL_PATH_RE = re.compile(
    r'(?:\b[A-Za-z]:\\|(?<!\w)/(?:app|home|Users|srv|var|tmp)/)[^\s"\']+'
)
_HTTP_STATUS_RE = re.compile(r'(?i)\bHTTP(?: Error| status|:)?\s+(\d{3})\b')
_EXTRACTOR_RE = re.compile(r'\[((?:youtube|youtu\.be|generic)(?::[a-z_]+)?)\]', re.I)

# yt-dlp 2026.12.x challenge solvers require these minimum JS runtime versions.
_JS_RUNTIME_MIN_VERSIONS = {
    'deno': (2, 3, 0),
    'node': (22, 0, 0),
    'bun': (1, 2, 11),
}
_JS_RUNTIME_CACHE = {}
_JS_RUNTIME_WARNED = False


class _CapturingLogger:
    """Collect yt-dlp's own diagnostics in memory instead of raw stderr.

    yt-dlp writes HTTP errors, extractor warnings and challenge details through
    this logger, so we can record status/reason safely in structured app logs.
    """

    def __init__(self, limit=40):
        self.lines = []
        self.limit = limit

    def _add(self, level, message):
        text = str(message).strip()
        if text:
            self.lines.append((level, text))
            if len(self.lines) > self.limit:
                del self.lines[:-self.limit]

    def debug(self, message):
        self._add('debug', message)

    def info(self, message):
        self._add('info', message)

    def warning(self, message):
        self._add('warning', message)

    def error(self, message):
        self._add('error', message)


def _safe_log_text(text):
    """Redact credentials, cookies, tokens and server paths from diagnostic text."""
    cleaned = _CREDENTIAL_URL_RE.sub(r'\1***@', str(text or ''))
    cleaned = _SECRET_HEADER_RE.sub(r'\1=***', cleaned)
    cleaned = _SECRET_QUERY_RE.sub(r'\1=***', cleaned)
    return _LOCAL_PATH_RE.sub('<redacted-path>', cleaned).replace('\r', ' ').replace('\n', ' ')


def _loggable_error_line(error):
    text = str(error).strip() if str(error).strip() else 'unknown error'
    return _safe_log_text(text.splitlines()[0])


def _http_status_from(*texts):
    for text in texts:
        for line in str(text or '').splitlines():
            match = _HTTP_STATUS_RE.search(line)
            if match:
                return match.group(1)
    return 'none'


def _extractor_from(*texts):
    for text in texts:
        match = _EXTRACTOR_RE.search(str(text or ''))
        if match:
            return match.group(1)
    return 'unknown'


def _failure_reason(detail, http_status='none', bot_attempts=0, js_runtime_available=True):
    """Return a stable diagnostic code for server logs."""
    text = (detail or '').lower()
    if 'download cancelled' in text:
        return 'cancelled'
    if http_status == '429' or any(marker in text for marker in _RATE_LIMIT_MARKERS):
        return 'http_429'
    if any(marker in text for marker in _TIMEOUT_MARKERS):
        return 'timeout'
    if any(marker in text for marker in _NETWORK_MARKERS) or http_status.startswith('5'):
        return 'network_failure'
    if any(marker in text for marker in _AUTH_MARKERS):
        return 'authentication_required'
    if any(marker in text for marker in _UNAVAILABLE_MARKERS):
        return 'video_unavailable'
    if any(marker in text for marker in _DRM_MARKERS):
        return 'drm_protected'
    if not js_runtime_available and 'no video formats found' in text:
        return 'missing_js_runtime'
    if any(marker in text for marker in _UNSUPPORTED_FORMAT_MARKERS):
        return 'unsupported_format'
    if any(marker in text for marker in _BOT_MARKERS + _FORBIDDEN_MARKERS) or http_status == '403':
        return 'server_ip_blocked' if bot_attempts >= 2 else 'bot_verification_or_403'
    return 'unknown_extractor_error'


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


def _api_key():
    return (os.getenv('YOUTUBE_API_KEY') or '').strip()


def _youtube_mode():
    """Return the active YouTube integration mode.

    - ``embed``: YouTube Data API v3 metadata + official embedded player only.
      Server-side YouTube downloads return HTTP 503.
    - ``ytdlp``: Attempt yt-dlp extraction/download (with safe fallback to
      Data API v3 metadata + embed on HTTP 503 restrictions when an API key
      is configured).
    - ``auto`` (default): Use ``embed`` when ``YOUTUBE_API_KEY`` is configured,
      otherwise ``ytdlp``.
    """
    configured = (os.getenv('YOUTUBE_MODE') or 'auto').strip().lower()
    if configured in ('embed', 'ytdlp'):
        return configured
    return 'embed' if _api_key() else 'ytdlp'


def _ytdlp_version():
    version_module = getattr(yt_dlp, 'version', None)
    return getattr(version_module, '__version__', 'unknown')


def availability():
    """Return non-sensitive platform availability status for YouTube."""
    mode = _youtube_mode()
    has_api_key = bool(_api_key())
    js_available = _js_runtime_available()
    if mode == 'embed':
        return {
            'mode': 'embed',
            'metadataAvailable': has_api_key,
            'downloadAvailable': False,
            'embedSupported': True,
            'jsRuntimeAvailable': js_available,
            'ytDlpVersion': _ytdlp_version(),
            'status': 'metadata_only' if has_api_key else 'unavailable',
            'message': (
                'YouTube videos and Shorts open as official previews with video details. '
                'Direct downloads aren\'t available from this server. Video owners can '
                'download their own uploads via YouTube Studio or Google Takeout.'
                if has_api_key
                else 'YouTube previews are temporarily unavailable right now. Please try again later.'
            ),
        }
    return {
        'mode': 'ytdlp',
        'metadataAvailable': True,
        'downloadAvailable': js_available,
        'embedSupported': has_api_key,
        'jsRuntimeAvailable': js_available,
        'ytDlpVersion': _ytdlp_version(),
        'status': 'available' if js_available else 'degraded',
        'message': (
            'YouTube extraction via yt-dlp is enabled. Cloud/server IPs may still encounter '
            'YouTube bot verification.'
            if js_available
            else 'No supported JavaScript runtime (Deno >=2.3 or Node.js >=22) was detected for yt-dlp.'
        ),
    }


def _extract_video_id(url):
    url = normalize_url(url)
    parsed = urlparse(url)
    host = (parsed.hostname or '').lower()
    path = parsed.path or ''
    if host == 'youtu.be':
        candidate = path.lstrip('/').split('/')[0]
    elif path.startswith('/shorts/'):
        candidate = path.split('/')[2] if len(path.split('/')) > 2 else ''
    elif path.startswith('/embed/'):
        candidate = path.split('/')[2] if len(path.split('/')) > 2 else ''
    elif path.startswith('/live/'):
        candidate = path.split('/')[2] if len(path.split('/')) > 2 else ''
    elif path == '/watch':
        candidate = (parse_qs(parsed.query).get('v') or [''])[0]
    else:
        candidate = ''
    candidate = (candidate or '').strip()
    if not re.fullmatch(r'[A-Za-z0-9_-]{6,20}', candidate):
        raise ServiceError('Could not determine the YouTube video ID from this URL.')
    return candidate


def _height_from(quality):
    match = re.search(r'(\d{3,4})p', quality or '')
    return int(match.group(1)) if match else None


def _bitrate_from(quality):
    return str(normalize_audio_bitrate(quality))


def _iso8601_duration_to_seconds(value):
    match = re.fullmatch(r'PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?', value or '')
    if not match:
        return 0
    hours = int(match.group(1) or 0)
    minutes = int(match.group(2) or 0)
    seconds = int(match.group(3) or 0)
    return hours * 3600 + minutes * 60 + seconds


def _parse_upload_date(value):
    match = re.match(r'^(\d{4})-(\d{2})-(\d{2})', value or '')
    if not match:
        return 'Recently'
    year, month, _day = match.groups()
    try:
        from datetime import datetime
        return datetime(int(year), int(month), 1).strftime('%b %Y')
    except ValueError:
        return 'Recently'


def _thumbnail(item):
    thumbs = ((item.get('snippet') or {}).get('thumbnails') or {})
    for key in ('maxres', 'standard', 'high', 'medium', 'default'):
        url = (thumbs.get(key) or {}).get('url')
        if url:
            return url
    video_id = item.get('id')
    if video_id:
        return f'https://i.ytimg.com/vi/{video_id}/hqdefault.jpg'
    return None


def _user_message_for_status(status):
    if status == 403:
        return 'YouTube access was restricted for this server request (403). Please try again later.'
    if status == 429:
        return 'YouTube is rate-limiting requests right now (429). Please try again later.'
    if isinstance(status, int) and status >= 500:
        return 'YouTube is temporarily unavailable. Please try again later.'
    return 'YouTube metadata could not be loaded right now. Please try again later.'


def _classify_error(detail, js_runtime_available=True):
    """Map a yt-dlp error line to an accurate, credential-free public message.

    The original exception is preserved in internal_message for diagnostics;
    only sanitized text appears in public_message.
    """
    safe = _safe_log_text(detail)
    # Preserve the original exception type name for internal diagnostics.
    orig_type = getattr(detail, '__class__', type(detail)).__name__ if not isinstance(detail, str) else 'string'
    text = (detail or '').lower()

    if 'download cancelled' in text:
        return ServiceError('Download cancelled.', f'YouTube cancellation: {safe}')
    if any(marker in text for marker in _RATE_LIMIT_MARKERS):
        return ServiceError(
            'YouTube is rate-limiting this server right now. Wait a few minutes and try again.',
            f'YouTube HTTP 429: {safe}',
            status_code=503,
        )
    if any(marker in text for marker in _TIMEOUT_MARKERS + _NETWORK_MARKERS):
        return ServiceError(
            'Network connection failed.',
            f'YouTube network failure: {safe}',
            status_code=503,
        )
    if any(marker in text for marker in _AUTH_MARKERS):
        return ServiceError(
            'This video requires authentication.',
            f'YouTube authentication required: {safe}',
        )
    if any(marker in text for marker in _UNAVAILABLE_MARKERS):
        return ServiceError(
            'This video is unavailable.',
            f'YouTube video unavailable: {safe}',
        )
    if any(marker in text for marker in _DRM_MARKERS):
        return ServiceError(
            'This YouTube video is DRM-protected and cannot be downloaded.',
            f'YouTube DRM protection: {safe}',
        )
    if not js_runtime_available and 'no video formats found' in text:
        return ServiceError(
            'YouTube temporarily restricted downloads from this server. Please try again later.',
            f'YouTube missing JavaScript runtime: {safe}',
            status_code=503,
        )
    if any(marker in text for marker in _UNSUPPORTED_FORMAT_MARKERS):
        return ServiceError(
            'This YouTube video has no downloadable format in the requested quality. Try another quality or format.',
            f'YouTube unsupported format: {safe}',
        )
    if any(marker in text for marker in _BOT_MARKERS + _FORBIDDEN_MARKERS) or 'http error 403' in text:
        return ServiceError(
            'YouTube temporarily restricted downloads from this server (bot verification). Please try again later.',
            f'YouTube bot check / server IP blocked / HTTP 403: {safe}',
            status_code=503,
        )
    # Generic fallback: include original type and sanitized detail for debugging.
    return ServiceError(
        'YouTube temporarily restricted downloads. Please try again later.',
        f'YouTube metadata lookup failed [{orig_type}]: {safe}',
        status_code=503,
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


def _configured_js_runtimes():
    configured = os.getenv('YOUTUBE_JS_RUNTIMES', 'deno,node')
    supported = ('deno', 'node', 'bun', 'quickjs')
    names = [
        name.strip().lower()
        for name in configured.split(',')
        if name.strip().lower() in supported
    ]
    return names or ['deno', 'node']


def _js_runtime_available():
    """Check whether at least one yt-dlp-supported JS runtime version is installed."""
    import subprocess

    names = _configured_js_runtimes()
    key = ','.join(names)
    if key in _JS_RUNTIME_CACHE:
        return _JS_RUNTIME_CACHE[key]
    available = False
    for name in names:
        path = shutil.which(name)
        if not path:
            continue
        minimum = _JS_RUNTIME_MIN_VERSIONS.get(name)
        if minimum is None:
            available = True
            continue
        try:
            result = subprocess.run(
                [path, '--version'],
                capture_output=True,
                text=True,
                timeout=3,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            continue
        match = re.search(r'(\d+)\.(\d+)(?:\.(\d+))?', result.stdout or result.stderr or '')
        if match:
            version = (int(match.group(1)), int(match.group(2)), int(match.group(3) or 0))
            if version >= minimum:
                available = True
    _JS_RUNTIME_CACHE[key] = available
    return available


def _js_runtime_options():
    """Enable configured JavaScript runtimes needed for modern yt-dlp."""
    global _JS_RUNTIME_WARNED
    names = _configured_js_runtimes()
    if not _js_runtime_available() and not _JS_RUNTIME_WARNED:
        logger.warning(
            'youtube_js_runtime_missing configured=%s (install Deno >=2.3 or Node.js >=22 with yt-dlp-ejs)',
            ','.join(names),
        )
        _JS_RUNTIME_WARNED = True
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
        'logger': _CapturingLogger(),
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


def _log_extract_failure(attempts, http_status, extractor, reason, server_ip_blocked):
    """Log a structured, credential-free diagnostic summary for operators."""
    configured_runtimes = os.getenv('YOUTUBE_JS_RUNTIMES', 'deno,node')
    logger.error(
        'youtube_extract_failed mode=%s yt_dlp_version=%s attempts=%d http_status=%s '
        'extractor=%s reason=%s server_ip_blocked=%s js_runtime_available=%s '
        'js_runtimes=%s api_key_configured=%s cookies_configured=%s proxy_configured=%s',
        _youtube_mode(),
        _ytdlp_version(),
        attempts,
        http_status,
        extractor,
        reason,
        server_ip_blocked,
        _js_runtime_available(),
        configured_runtimes,
        bool(_api_key()),
        bool(_cookie_options()),
        bool(os.getenv('YOUTUBE_PROXY')),
    )


def _extract(url):
    """Return (info, options) using a bounded number of player-client batches."""
    _progress_hook, cancel_event = _request_hooks()
    url = normalize_url(url)
    playlist = _is_playlist_url(url)
    errors = []
    js_available = _js_runtime_available()
    max_attempts = min(
        len(PLAYER_CLIENT_BATCHES),
        1 + _int_env('YOUTUBE_MAX_RETRIES', 2, minimum=0, maximum=4),
    )
    bot_attempts = 0
    last_status, last_extractor, last_reason = 'none', 'unknown', 'unknown_extractor_error'

    for index, clients in enumerate(PLAYER_CLIENT_BATCHES[:max_attempts]):
        _check_cancelled(cancel_event)
        options = _base_options(clients, playlist=playlist)
        capture = options['logger']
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
            safe_detail = _loggable_error_line(error)
            # Preserve the original exception type for internal diagnostics.
            orig_type = getattr(error, '__class__', type(error)).__name__
            captured = '\n'.join(message for _level, message in capture.lines)
            status = _http_status_from(safe_detail, captured)
            extractor = _extractor_from(safe_detail, captured)
            reason = _failure_reason(safe_detail, status, bot_attempts + 1, js_available)
            last_status, last_extractor, last_reason = status, extractor, reason
            errors.append(safe_detail)
            logger.warning(
                'youtube_extract_attempt_failed attempt=%d batch=%s http_status=%s '
                'extractor=%s reason=%s detail=%s error_type=%s',
                index + 1, label, status, extractor, reason, safe_detail, orig_type,
            )
            lowered = safe_detail.lower()
            fatal = (
                _UNAVAILABLE_MARKERS + _AUTH_MARKERS + _DRM_MARKERS + _UNSUPPORTED_FORMAT_MARKERS
            )
            transient = _RATE_LIMIT_MARKERS + _TIMEOUT_MARKERS + _NETWORK_MARKERS
            if any(marker in lowered for marker in fatal):
                _log_extract_failure(index + 1, status, extractor, reason, False)
                raise _classify_error(safe_detail, js_runtime_available=js_available) from error
            if any(marker in lowered for marker in _BOT_MARKERS + _FORBIDDEN_MARKERS) or status == '403':
                # Try one alternate client batch, then stop rather than loop forever.
                bot_attempts += 1
                if bot_attempts >= 2:
                    _log_extract_failure(index + 1, status, extractor, reason, True)
                    raise _classify_error(safe_detail, js_runtime_available=js_available) from error
            elif not any(marker in lowered for marker in transient):
                _log_extract_failure(index + 1, status, extractor, reason, False)
                raise _classify_error(safe_detail, js_runtime_available=js_available) from error
            if index + 1 < max_attempts:
                wait = _backoff_seconds(index)
                if cancel_event is not None:
                    cancel_event.wait(wait)
                else:
                    time.sleep(wait)
                _check_cancelled(cancel_event)

    _log_extract_failure(len(errors), last_status, last_extractor, last_reason, False)
    raise _classify_error(errors[0] if errors else 'unknown error', js_runtime_available=js_available)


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


def get_info_via_api(url, fallback_reason=None):
    """Fetch authorized YouTube metadata via YouTube Data API v3.

    Metadata API access does NOT provide video file downloads. Playback uses
    the official YouTube embedded player.
    """
    url = normalize_url(url)
    if _is_playlist_url(url):
        raise ServiceError(
            'Playlist metadata lookup is not supported in embed mode. Paste a single YouTube video URL.',
            'Playlist URL requested in YouTube Data API embed mode',
            status_code=400,
        )

    video_id = _extract_video_id(url)
    key = _api_key()
    if not key:
        raise ServiceError(
            'YouTube previews are temporarily unavailable right now. Please try again later.',
            'YOUTUBE_API_KEY is missing',
            status_code=503,
        )

    endpoint = (
        'https://www.googleapis.com/youtube/v3/videos'
        f'?part=snippet,contentDetails,statistics&id={video_id}&key={key}'
    )
    headers = {'Accept': 'application/json', 'User-Agent': 'Downly/1.3 (+https://downly.local)'}
    request = Request(endpoint, headers=headers)
    try:
        with urlopen(request, timeout=_int_env('YOUTUBE_SOCKET_TIMEOUT', 12)) as response:
            status = getattr(response, 'status', 200)
            body = response.read().decode('utf-8', errors='replace')
    except HTTPError as error:
        raw_body = error.read().decode('utf-8', errors='replace') if hasattr(error, 'read') else ''
        safe_body = _safe_log_text(raw_body[:240])
        logger.error(
            'youtube_data_api_failed http_status=%s reason=http_error api_key_configured=True detail=%s',
            error.code,
            safe_body,
        )
        raise ServiceError(
            _user_message_for_status(error.code),
            f'YouTube Data API HTTP {error.code}: {safe_body}',
            status_code=503 if error.code in (403, 429) or error.code >= 500 else 502,
        ) from error
    except (URLError, TimeoutError, OSError) as error:
        logger.error(
            'youtube_data_api_failed http_status=none reason=network_or_timeout error_type=%s api_key_configured=True',
            type(error).__name__,
        )
        raise ServiceError(
            'YouTube metadata service timed out or could not be reached. Please try again later.',
            f'YouTube Data API request failed: {type(error).__name__}',
            status_code=503,
        ) from error

    if status >= 400:
        logger.warning('youtube_data_api_http_error status=%s', status)
        raise ServiceError(
            _user_message_for_status(status),
            f'YouTube Data API HTTP {status}',
            status_code=503 if status in (403, 429) or status >= 500 else 502,
        )

    try:
        payload = json.loads(body)
    except ValueError as error:
        logger.error('youtube_data_api_failed reason=invalid_json')
        raise ServiceError(
            'YouTube returned an unexpected metadata response. Please try again later.',
            'YouTube Data API returned invalid JSON',
            status_code=502,
        ) from error

    items = payload.get('items') or []
    if not items:
        raise ServiceError('This video is unavailable.', 'YouTube Data API returned no items')

    item = items[0]
    snippet = item.get('snippet') or {}
    details = item.get('contentDetails') or {}
    statistics = item.get('statistics') or {}
    duration_seconds = _iso8601_duration_to_seconds(details.get('duration'))
    raw_views = statistics.get('viewCount')
    views = format_views(int(raw_views)) if raw_views and str(raw_views).isdigit() else '—'

    notice = fallback_reason or (
        'YouTube previews show video details and the official player, not downloadable files. '
        'If you own this video, you can download your copy from YouTube Studio or Google Takeout.'
    )

    return {
        'id': item.get('id') or video_id,
        'platform': 'youtube',
        'platformLabel': 'YouTube',
        'type': detect_content_type(url, 'youtube'),
        'title': snippet.get('title') or 'Untitled YouTube video',
        'author': snippet.get('channelTitle') or 'Unknown channel',
        'duration': format_duration(duration_seconds),
        'durationSeconds': int(duration_seconds),
        'views': views,
        'published': _parse_upload_date(snippet.get('publishedAt')),
        'thumbnail': _thumbnail(item),
        'embedUrl': f'https://www.youtube.com/embed/{video_id}',
        'watchUrl': f'https://www.youtube.com/watch?v={video_id}',
        'availabilityMode': 'embed',
        'availabilityNotice': notice,
        # Metadata API access does NOT provide downloadable media streams.
        'formats': [],
        'qualities': [],
        'audioBitrates': [],
    }


def get_info(url, cancel_event=None):
    url = normalize_url(url)
    if _youtube_mode() == 'embed':
        return get_info_via_api(url)

    try:
        if cancel_event is not None:
            with request_context(cancel_event=cancel_event):
                info, _options = _extract(url)
        else:
            info, _options = _extract(url)
    except ServiceError as error:
        if error.status_code == 503 and _api_key() and not _is_playlist_url(url):
            logger.warning(
                'youtube_info_fallback_to_embed mode=%s reason=%s',
                _youtube_mode(),
                _safe_log_text(error.public_message),
            )
            return get_info_via_api(url, fallback_reason=error.public_message)
        raise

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
    if _youtube_mode() == 'embed':
        raise ServiceError(
            'Direct YouTube downloads aren\'t available on this server. '
            'You can watch this video using the official preview or open it on YouTube. '
            'If you own this video, you can download your copy from YouTube Studio or Google Takeout.',
            'YouTube server-side download disabled (YOUTUBE_MODE=embed)',
            status_code=503,
        )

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
    options = dict(working_options)

    folder = os.path.join(ensure_download_dir(), uuid.uuid4().hex)
    try:
        os.makedirs(folder, exist_ok=True)
        with _download_slot():
            _check_cancelled(cancel_event)
            _throttle(cancel_event)
            ffmpeg = ffmpeg_binary()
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
        capture = options.get('logger') if isinstance(options.get('logger'), _CapturingLogger) else None
        safe_detail = _loggable_error_line(error)
        captured = '\n'.join(message for _level, message in capture.lines) if capture else ''
        status = _http_status_from(safe_detail, captured)
        extractor = _extractor_from(safe_detail, captured)
        reason = _failure_reason(safe_detail, status, 2, _js_runtime_available())
        logger.error(
            'youtube_download_failed http_status=%s extractor=%s reason=%s '
            'server_ip_blocked=%s js_runtime_available=%s cookies_configured=%s '
            'proxy_configured=%s detail=%s',
            status,
            extractor,
            reason,
            reason == 'server_ip_blocked',
            _js_runtime_available(),
            bool(_cookie_options()),
            bool(os.getenv('YOUTUBE_PROXY')),
            safe_detail,
        )
        _remove_job(folder)
        raise _classify_error(safe_detail, js_runtime_available=_js_runtime_available()) from error

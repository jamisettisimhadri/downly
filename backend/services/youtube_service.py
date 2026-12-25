import config  # noqa: F401  Loads backend/.env for local development.
import json
import logging
import os
import re
import time
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, quote, urlparse
from urllib.request import Request, urlopen

from errors import ServiceError

from .common import detect_content_type, format_duration, format_views, normalize_url

logger = logging.getLogger('downly')

YOUTUBE_API_BASE = 'https://www.googleapis.com/youtube/v3/videos'
EMBED_BASE = 'https://www.youtube.com/embed/'
_REQUEST_HOOKS = ContextVar('downly_youtube_hooks', default=(None, None))
_MAX_RETRIES = 2  # at most two retries (3 attempts total) for transient upstream failures
_BACKOFF_BASE_SECONDS = 1.0


@contextmanager
def request_context(progress_hook=None, cancel_event=None):
    """Compatibility context for request-scoped hooks (no server-side YouTube download)."""
    token = _REQUEST_HOOKS.set((progress_hook, cancel_event))
    try:
        yield
    finally:
        _REQUEST_HOOKS.reset(token)


def _check_cancelled(cancel_event):
    if cancel_event is not None and cancel_event.is_set():
        raise ServiceError('Download cancelled.', 'YouTube request cancelled by client')


def _api_key():
    return (os.getenv('YOUTUBE_API_KEY') or '').strip()


def _is_playlist_url(url):
    return urlparse(normalize_url(url)).path.rstrip('/') == '/playlist'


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
    elif path == '/watch':
        candidate = (parse_qs(parsed.query).get('v') or [''])[0]
    else:
        candidate = ''
    candidate = (candidate or '').strip()
    if not re.fullmatch(r'[A-Za-z0-9_-]{6,20}', candidate):
        raise ValueError('Could not determine the YouTube video ID from this URL.')
    return candidate


def _iso8601_duration_to_seconds(value):
    # PT#H#M#S
    match = re.fullmatch(r'PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?', value or '')
    if not match:
        return 0
    hours = int(match.group(1) or 0)
    minutes = int(match.group(2) or 0)
    seconds = int(match.group(3) or 0)
    return hours * 3600 + minutes * 60 + seconds


def _parse_upload_date(value):
    # 2024-05-01T12:34:56Z -> May 2024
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


def _sleep_backoff(attempt, cancel_event=None):
    # attempt is 0-based for the retry being scheduled
    delay = min(8.0, _BACKOFF_BASE_SECONDS * (2 ** attempt))
    if cancel_event is not None:
        if cancel_event.wait(delay):
            raise ServiceError('Download cancelled.', 'YouTube request cancelled by client')
    else:
        time.sleep(delay)


def _fetch_json(url, cancel_event=None, timeout=10):
    headers = {'Accept': 'application/json', 'User-Agent': 'Downly/1.3 (+https://downly.local)'}
    last_error = None
    for attempt in range(_MAX_RETRIES + 1):
        _check_cancelled(cancel_event)
        try:
            request = Request(url, headers=headers)
            with urlopen(request, timeout=timeout) as response:  # nosec - URL is fixed YouTube API endpoint
                status = getattr(response, 'status', 200)
                body = response.read().decode('utf-8', errors='replace')
            if status >= 400:
                logger.warning('youtube_api_http_error status=%s attempt=%s', status, attempt + 1)
                if status in (403, 429) or status >= 500:
                    last_error = (status, body)
                    if attempt < _MAX_RETRIES:
                        _sleep_backoff(attempt, cancel_event)
                        continue
                raise ServiceError(_user_message_for_status(status), f'YouTube API HTTP {status}: {body[:200]}')
            return json.loads(body)
        except HTTPError as error:
            status = int(getattr(error, 'code', 0) or 0)
            body = ''
            try:
                body = error.read().decode('utf-8', errors='replace')
            except Exception:
                body = ''
            logger.warning('youtube_api_http_error status=%s attempt=%s', status, attempt + 1)
            if status in (403, 429) or status >= 500:
                last_error = (status, body)
                if attempt < _MAX_RETRIES:
                    _sleep_backoff(attempt, cancel_event)
                    continue
            code = 503 if status in (403, 429) or status >= 500 else 502
            raise ServiceError(_user_message_for_status(status), f'YouTube API HTTP {status}: {body[:200]}', status_code=code) from error
        except (URLError, TimeoutError, ValueError, json.JSONDecodeError) as error:
            logger.warning('youtube_api_network_error attempt=%s type=%s', attempt + 1, type(error).__name__)
            last_error = ('network', str(error))
            if attempt < _MAX_RETRIES:
                _sleep_backoff(attempt, cancel_event)
                continue
            raise ServiceError(
                'Could not reach YouTube right now. Please try again later.',
                f'YouTube API network/parse error: {type(error).__name__}',
            ) from error
    status = last_error[0] if last_error else 'unknown'
    code = 503 if status in (403, 429, 'network') or (isinstance(status, int) and status >= 500) else 502
    raise ServiceError(_user_message_for_status(status), f'YouTube API failed after retries: {status}', status_code=code)


def _user_message_for_status(status):
    if status == 403:
        return 'YouTube access was restricted for this server request (403). Please try again later.'
    if status == 429:
        return 'YouTube is rate-limiting requests right now (429). Please try again later.'
    if isinstance(status, int) and status >= 500:
        return 'YouTube is temporarily unavailable. Please try again later.'
    return 'YouTube metadata could not be loaded right now. Please try again later.'


def get_info(url, cancel_event=None):
    """Fetch YouTube metadata via YouTube Data API v3 (no server-side media download)."""
    _progress_hook, context_cancel = _REQUEST_HOOKS.get()
    if cancel_event is None:
        cancel_event = context_cancel
    url = normalize_url(url)
    if _is_playlist_url(url):
        raise ValueError('Playlist downloads are not supported. Please paste a single YouTube video URL.')

    video_id = _extract_video_id(url)
    key = _api_key()
    if not key:
        raise ServiceError(
            'YouTube metadata is not configured on this server. Please try again later.',
            'YOUTUBE_API_KEY is missing',
        )

    endpoint = (
        f'{YOUTUBE_API_BASE}?part=snippet,contentDetails,statistics'
        f'&id={quote(video_id)}&key={quote(key)}'
    )
    payload = _fetch_json(endpoint, cancel_event=cancel_event, timeout=10)
    items = payload.get('items') or []
    if not items:
        raise ServiceError('This video is unavailable.')

    item = items[0]
    snippet = item.get('snippet') or {}
    details = item.get('contentDetails') or {}
    stats = item.get('statistics') or {}
    duration_seconds = _iso8601_duration_to_seconds(details.get('duration'))

    return {
        'id': item.get('id') or video_id,
        'platform': 'youtube',
        'platformLabel': 'YouTube',
        'type': detect_content_type(url, 'youtube'),
        'title': snippet.get('title') or 'Untitled YouTube video',
        'author': snippet.get('channelTitle') or 'Unknown channel',
        'duration': format_duration(duration_seconds),
        'durationSeconds': int(duration_seconds),
        'views': format_views(stats.get('viewCount')),
        'published': _parse_upload_date(snippet.get('publishedAt')),
        'thumbnail': _thumbnail(item),
        'embedUrl': f'{EMBED_BASE}{video_id}',
        'watchUrl': f'https://www.youtube.com/watch?v={video_id}',
        # No server-side YouTube file downloads.
        'formats': [],
        'qualities': [],
        'audioBitrates': [],
    }


def download(url, file_format='mp4', quality=None, title=None, progress_hook=None, cancel_event=None):
    """YouTube media is not downloaded server-side (policy/compliance-safe mode)."""
    raise ServiceError(
        'This server does not download YouTube media. Open the video on YouTube to watch it.',
        'YouTube server-side download disabled by configuration',
        status_code=503,
    )


def runtime_diagnostics():
    """Safe runtime diagnostics (no secrets)."""
    return {
        'yt_dlp_version': 'disabled',
        'js_runtime_available': False,
        'js_runtimes_configured': [],
        'cookies_configured': False,
        'proxy_configured': False,
        'ffmpeg_available': False,
        'youtube_api_key_configured': bool(_api_key()),
        'mode': 'metadata_embed_only',
    }

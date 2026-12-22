import config  # noqa: F401  Loads backend/.env for local development.
import logging
import os
import re
import shutil
import uuid
from datetime import datetime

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

# YouTube often challenges a single client with "Sign in to confirm you're not
# a bot". Passing a batch lets yt-dlp fall back between clients inside one
# request, then we also try a second batch and the default client.
PLAYER_CLIENT_BATCHES = (
    ('web_embedded', 'mweb', 'tv', 'android', 'ios', 'web_safari'),
    ('web', 'web_creator', 'android_vr', 'tv_simply', 'web_music'),
    None,
)
PLAYER_CLIENTS = PLAYER_CLIENT_BATCHES[0]

_UNAVAILABLE_MARKERS = (
    'unavailable',
    'private video',
    'this video is private',
    'this video has been removed',
    'this video does not exist',
    'not available in your country',
)
_DRM_MARKERS = ('drm protected', 'drm-protected')
_BOT_MARKERS = (
    'sign in to confirm',
    'not a bot',
    'bot check',
    'cookies',
    'login required',
    'sign in to verify',
)
_AGE_MARKERS = (
    'age-verification',
    'age verification',
    'age-restricted',
    'age restricted',
    'sign in to verify your age',
)
_RATE_LIMIT_MARKERS = ('http error 429', '429 too many requests', 'too many requests')
_FORBIDDEN_MARKERS = ('http error 403', '403 forbidden', 'access denied', 'permission denied')
_TIMEOUT_MARKERS = ('timed out', 'timeout', 'temporarily unavailable', 'connection reset')
_UNSUPPORTED_FORMAT_MARKERS = (
    'requested format is not available',
    'unsupported format',
    'no video formats found',
    'no audio formats found',
)


def _int_env(name: str, default: int, minimum: int = 1) -> int:
    try:
        return max(minimum, int(os.getenv(name, str(default))))
    except ValueError:
        return default


def _height_from(quality):
    match = re.search(r'(\d{3,4})p', quality or '')
    return int(match.group(1)) if match else None


def _bitrate_from(quality):
    return str(normalize_audio_bitrate(quality))


def _classify_error(detail):
    """Map a sanitized yt-dlp error line to an accurate public message."""
    text = (detail or '').lower()
    if any(marker in text for marker in _RATE_LIMIT_MARKERS):
        return ServiceError(
            'YouTube is rate-limiting this server right now. Wait a few minutes and try again.',
            f'YouTube HTTP 429: {detail}',
        )
    if any(marker in text for marker in _FORBIDDEN_MARKERS):
        return ServiceError(
            'YouTube refused this request (HTTP 403). Try again shortly or configure authorized cookies.',
            f'YouTube HTTP 403: {detail}',
        )
    if any(marker in text for marker in _TIMEOUT_MARKERS):
        return ServiceError(
            'YouTube did not respond in time. Check the network connection and try again.',
            f'YouTube network timeout: {detail}',
        )
    if any(marker in text for marker in _UNAVAILABLE_MARKERS):
        return ServiceError(
            'This YouTube video is unavailable, private, or has been removed.',
            f'YouTube video unavailable: {detail}',
        )
    if any(marker in text for marker in _DRM_MARKERS):
        return ServiceError(
            'This YouTube video is DRM-protected and cannot be downloaded.',
            f'YouTube DRM protection: {detail}',
        )
    if any(marker in text for marker in _AGE_MARKERS):
        return ServiceError(
            'This YouTube video requires sign-in confirmation and cannot be downloaded anonymously.',
            f'YouTube age verification: {detail}',
        )
    if any(marker in text for marker in _BOT_MARKERS):
        return ServiceError(
            'YouTube requires sign-in verification or detected a bot on this server. Configure browser cookies or try again shortly.',
            f'YouTube sign-in / bot check: {detail}',
        )
    if any(marker in text for marker in _UNSUPPORTED_FORMAT_MARKERS):
        return ServiceError(
            'This YouTube video has no downloadable format in the requested quality. Try another quality or format.',
            f'YouTube unsupported format: {detail}',
        )
    return ServiceError(
        'YouTube did not return a usable video right now. Try again shortly or configure browser cookies.',
        f'YouTube metadata lookup failed: {detail}',
    )


def _cookie_options():
    """Return optional cookie settings, including a default cookies/youtube.txt."""
    explicit = os.getenv('YOUTUBE_COOKIES_FILE')
    if explicit:
        if os.path.isfile(explicit):
            return {'cookiefile': explicit}
        logger.warning('Configured YouTube cookie file was not found')
    else:
        backend_dir = os.path.dirname(os.path.dirname(__file__))
        for candidate in (
            os.path.join(backend_dir, 'cookies', 'youtube.txt'),
            os.path.join(os.path.dirname(backend_dir), 'cookies', 'youtube.txt'),
            os.path.join('/app', 'cookies', 'youtube.txt'),
        ):
            if os.path.isfile(candidate):
                return {'cookiefile': candidate}

    browser = os.getenv('YOUTUBE_COOKIES_FROM_BROWSER')
    if browser:
        parts = [part.strip() for part in browser.split(',') if part.strip()]
        if parts:
            return {'cookiesfrombrowser': tuple(parts)}
    return {}


def _base_options(clients=None):
    options = {
        'quiet': True,
        'no_warnings': True,
        'noprogress': True,
        'noplaylist': True,
        'socket_timeout': _int_env('YOUTUBE_SOCKET_TIMEOUT', 12),
        'retries': 1,
        'extractor_retries': 1,
    }
    proxy = os.getenv('YOUTUBE_PROXY')
    if proxy:
        options['proxy'] = proxy

    options.update(_cookie_options())

    if clients:
        options['extractor_args'] = {'youtube': {'player_client': list(clients)}}
    return options


def _extract(url):
    """Return (info, options) using the first YouTube client batch that works."""
    errors = []
    for clients in PLAYER_CLIENT_BATCHES:
        options = _base_options(clients)
        label = ','.join(clients) if clients else 'default'
        try:
            with yt_dlp.YoutubeDL(options) as ydl:
                info = ydl.extract_info(url, download=False)
            if info:
                return info, options
            errors.append(f'{label}: no metadata returned')
        except Exception as error:
            first_line = str(error).splitlines()[0] if str(error) else 'unknown error'
            errors.append(first_line)
            logger.warning('YouTube client batch %s failed: %s', label, first_line)
            # Unavailable, private or DRM content will not succeed on another
            # client, so fail fast with an accurate message.
            lowered = first_line.lower()
            if any(marker in lowered for marker in _UNAVAILABLE_MARKERS + _DRM_MARKERS + _RATE_LIMIT_MARKERS):
                raise _classify_error(first_line) from error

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


def get_info(url):
    url = normalize_url(url)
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


def download(url, file_format='mp4', quality=None, title=None):
    url = normalize_url(url)
    file_format = (file_format or 'mp4').lower()
    if file_format not in ('mp4', 'mp3'):
        raise ServiceError('Supported formats are mp4 and mp3.')

    _info, working_options = _extract(url)

    folder = os.path.join(ensure_download_dir(), uuid.uuid4().hex)
    os.makedirs(folder, exist_ok=True)
    ffmpeg = ffmpeg_binary()

    options = dict(working_options)
    options.update({
        'outtmpl': os.path.join(folder, '%(id)s.%(ext)s'),
        'ffmpeg_location': ffmpeg,
    })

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

    try:
        with yt_dlp.YoutubeDL(options) as ydl:
            ydl.download([url])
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

import config  # noqa: F401  Loads backend/.env for local development.
import logging
import os
import re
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

# YouTube frequently challenges the default web client with "Sign in to
# confirm you're not a bot". These clients usually work without an account.
# They are tried in order until one returns metadata successfully.
PLAYER_CLIENTS = ('web_embedded', 'mweb', 'android', 'tv', 'ios', 'web_safari', None)


def _height_from(quality):
    match = re.search(r'(\d{3,4})p', quality or '')
    return int(match.group(1)) if match else None


def _bitrate_from(quality):
    return str(normalize_audio_bitrate(quality))


def _base_options(client=None):
    options = {
        'quiet': True,
        'no_warnings': True,
        'noplaylist': True,
        'socket_timeout': 20,
        'retries': 2,
    }

    # Optional cookies for videos that still require a signed-in session.
    cookie_file = os.getenv('YOUTUBE_COOKIES_FILE') or os.getenv('YOUTUBE_COOKIES')
    if cookie_file and os.path.isfile(cookie_file):
        options['cookiefile'] = cookie_file
    else:
        browser = os.getenv('YOUTUBE_COOKIES_FROM_BROWSER')
        if browser:
            parts = [part.strip() for part in browser.split(',') if part.strip()]
            options['cookiesfrombrowser'] = tuple(parts)

    if client:
        options['extractor_args'] = {'youtube': {'player_client': [client]}}
    return options


def _extract(url):
    """Return (info, options) using the first YouTube client that works."""
    errors = []
    for client in PLAYER_CLIENTS:
        options = _base_options(client)
        try:
            with yt_dlp.YoutubeDL(options) as ydl:
                info = ydl.extract_info(url, download=False)
            if info:
                return info, options
            errors.append(f'{client or "default"}: no metadata returned')
        except Exception as error:
            first_line = str(error).splitlines()[0] if str(error) else 'unknown error'
            errors.append(f'{client or "default"}: {first_line}')
            logger.warning('YouTube client %s failed: %s', client or 'default', first_line)

    detail = errors[0] if errors else 'unknown error'
    raise ServiceError(
        'YouTube blocked this request. Try again shortly or configure browser cookies.',
        f'YouTube metadata lookup failed: {detail}',
    )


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
        'type': detect_content_type(url, 'youtube'),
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


def download(url, file_format='mp4', quality=None, title=None):
    url = normalize_url(url)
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
    except ServiceError:
        raise
    except Exception as error:
        logger.exception('YouTube download failed')
        raise ServiceError(
            'The YouTube download failed. Try another format or try again later.',
            f'yt-dlp download error: {error}',
        ) from error

    source = find_downloaded_file(folder, extension)
    destination = os.path.join(folder, safe_filename(title, extension))
    if os.path.abspath(source) != os.path.abspath(destination):
        os.replace(source, destination)
    return destination

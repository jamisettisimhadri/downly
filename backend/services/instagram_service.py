import config  # noqa: F401  Loads backend/.env for local development.
import logging
import os
import re
import shutil
import socket
import subprocess
import threading
import uuid

import instaloader
from instaloader import exceptions as instagram_errors

from errors import ServiceError

from .common import (
    MAX_MEDIA_ITEMS,
    detect_content_type,
    ensure_download_dir,
    find_downloaded_file,
    format_duration,
    format_views,
    normalize_audio_bitrate,
    normalize_url,
    require_ffmpeg,
    safe_filename,
)

logger = logging.getLogger('downly')

# Instaloader sanitizes path separators in its target name, so downloads must
# run from inside the job folder with a plain target. Serialize those jobs to
# keep the process working directory safe.
_DOWNLOAD_LOCK = threading.Lock()
_IMAGE_FORMAT = 'jpg'
_VIDEO_FORMATS = ('mp4', 'mp3')
_AUDIO_BITRATES = [
    {'label': '320 kbps', 'size': '—', 'note': 'Studio'},
    {'label': '192 kbps', 'size': '—', 'note': 'High'},
    {'label': '128 kbps', 'size': '—', 'note': 'Standard'},
]
_VIDEO_QUALITIES = [{'label': 'Original', 'size': '—', 'note': 'Source quality'}]


def shortcode_from(url):
    url = normalize_url(url)
    match = re.search(r'/(?:reel|reels|p|tv)/([A-Za-z0-9_-]+)', url)
    if not match:
        raise ValueError('This does not look like an Instagram reel, post or video URL.')
    return match.group(1)


def _int_env(name: str, default: int, minimum: int = 1) -> int:
    try:
        return max(minimum, int(os.getenv(name, str(default))))
    except ValueError:
        return default


def _loader():
    loader = instaloader.Instaloader(
        download_pictures=True,
        download_videos=True,
        download_video_thumbnails=False,
        download_comments=False,
        save_metadata=False,
        quiet=True,
        request_timeout=_int_env('INSTAGRAM_REQUEST_TIMEOUT', 20),
        max_connection_attempts=1,
    )
    username = os.getenv('INSTAGRAM_USERNAME')
    password = os.getenv('INSTAGRAM_PASSWORD')
    if username and password:
        try:
            loader.login(username, password)
        except Exception as error:
            logger.error('Instagram login failed: %s', type(error).__name__)
            raise ServiceError(
                'Instagram credentials were rejected. Check the configured account.',
                f'Instagram login failed: {type(error).__name__}',
            ) from error
    return loader


def _errors_group(*names):
    return tuple(getattr(instagram_errors, name, ()) for name in names if hasattr(instagram_errors, name))


def _classify_error(error):
    """Convert an Instaloader/network error into an accurate public message."""
    name = type(error).__name__
    text = str(error).lower()
    status_hint = re.search(r'\b(403|429|404|400)\b', text)
    status = status_hint.group(0) if status_hint else ''

    if isinstance(error, _errors_group('TooManyRequestsException')) or '429' == status:
        return ServiceError(
            'Instagram is rate-limiting requests right now. Try again in a few minutes.',
            f'Instagram rate limit: {name}',
        )
    if isinstance(error, _errors_group(
        'LoginRequiredException', 'PrivateProfileNotFollowedException',
        'QueryReturnedForbiddenException', 'BadCredentialsException',
    )) or '403' == status:
        return ServiceError(
            'This Instagram post is private or restricted. Use a public link or configure authorized credentials.',
            f'Instagram access restricted: {name}',
        )
    if isinstance(error, _errors_group('QueryReturnedNotFoundException', 'QueryReturnedBadRequestException')) \
            or '404' == status:
        return ServiceError(
            'This Instagram post is unavailable or has been removed.',
            f'Instagram post not found: {name}',
        )
    if isinstance(error, (_errors_group('ConnectionException') + (TimeoutError, socket.timeout))) \
            or 'timed out' in text or 'timeout' in text:
        return ServiceError(
            'Instagram did not respond in time. Try again shortly.',
            f'Instagram network error: {name}',
        )
    return ServiceError(
        'This Instagram post is unavailable or private.',
        f'Instagram post lookup failed: {name}: {error}',
    )


def _post(url):
    loader = _loader()
    try:
        return instaloader.Post.from_shortcode(loader.context, shortcode_from(url))
    except ValueError:
        raise
    except ServiceError:
        raise
    except Exception as error:
        logger.error('Instagram post lookup failed: %s', type(error).__name__)
        raise _classify_error(error) from error


def _safe_thumbnail(url):
    return url if isinstance(url, str) and url.startswith(('https://', 'http://')) else None


def _media_nodes(post):
    """Return normalized metadata for each media item in a post or carousel."""
    nodes = []
    if getattr(post, 'typename', None) == 'GraphSidecar':
        try:
            for node in post.get_sidecar_nodes():
                nodes.append({
                    'is_video': bool(getattr(node, 'is_video', False)),
                    'display_url': _safe_thumbnail(getattr(node, 'display_url', None)),
                })
        except Exception as error:
            logger.warning('Could not read carousel media: %s', type(error).__name__)
            return []
    else:
        nodes.append({
            'is_video': bool(getattr(post, 'is_video', False)),
            'display_url': _safe_thumbnail(getattr(post, 'url', None)),
        })
    return nodes[:MAX_MEDIA_ITEMS]


def has_downloadable_video(post) -> bool:
    """Detect video in single-video posts and in carousels with mixed media."""
    return any(node['is_video'] for node in _media_nodes(post))


def _item_info(node, index, total, post):
    is_video = node['is_video']
    duration = ''
    views = '—'
    if is_video and total == 1:
        duration = format_duration(getattr(post, 'video_duration', 0))
        views = format_views(
            getattr(post, 'video_view_count', None) or getattr(post, 'video_play_count', None)
        )
    else:
        duration = '—'

    return {
        'index': index,
        'kind': 'video' if is_video else 'image',
        'title': f'{index + 1} of {total}' if total > 1 else 'Media',
        'formats': list(_VIDEO_FORMATS) if is_video else [_IMAGE_FORMAT],
        'qualities': list(_VIDEO_QUALITIES) if is_video else [],
        'audioBitrates': [dict(item) for item in _AUDIO_BITRATES] if is_video else [],
        'thumbnail': node['display_url'],
        'duration': duration,
        'views': views,
    }


def get_info(url):
    url = normalize_url(url)
    post = _post(url)
    nodes = _media_nodes(post)
    if not nodes:
        raise ServiceError('This Instagram post has no downloadable media.')

    total = len(nodes)
    items = [_item_info(node, index, total, post) for index, node in enumerate(nodes)]
    has_video = any(node['is_video'] for node in nodes)
    has_image = any(not node['is_video'] for node in nodes)

    formats = []
    if has_image:
        formats.append(_IMAGE_FORMAT)
    if has_video:
        formats.extend(_VIDEO_FORMATS)

    caption = (getattr(post, 'caption', None) or '').split('\n')[0].strip()
    title = caption or f'Instagram post by @{getattr(post, "owner_username", "creator")}'
    published = post.date.strftime('%b %Y') if getattr(post, 'date', None) else 'Recently'
    first_duration = next((item['duration'] for item in items if item['kind'] == 'video'), '—')

    return {
        'id': getattr(post, 'shortcode', None) or shortcode_from(url),
        'platform': 'instagram',
        'platformLabel': 'Instagram',
        'type': detect_content_type(url, 'instagram'),
        'title': title[:120],
        'author': f'@{getattr(post, "owner_username", "creator")}',
        'duration': first_duration,
        'durationSeconds': int(getattr(post, 'video_duration', 0) or 0) if has_video else 0,
        'views': format_views(
            getattr(post, 'video_view_count', None) or getattr(post, 'video_play_count', None)
        ) if has_video else '—',
        'published': published,
        'thumbnail': items[0]['thumbnail'],
        'formats': formats,
        'qualities': list(_VIDEO_QUALITIES) if has_video else [],
        'audioBitrates': [dict(item) for item in _AUDIO_BITRATES] if has_video else [],
        'mediaItems': items,
        'isCarousel': total > 1,
    }


def _remove_job(folder):
    try:
        shutil.rmtree(folder, ignore_errors=True)
    except OSError:
        logger.warning('Could not remove temporary download folder')


def _select_node(nodes, file_format, media_index):
    if media_index is not None:
        if media_index < 0 or media_index >= len(nodes):
            raise ServiceError('That media item is not available in this post.')
        node = nodes[media_index]
        wants_video = file_format in _VIDEO_FORMATS
        if wants_video != node['is_video']:
            kind = 'an image' if not node['is_video'] else 'a video'
            raise ServiceError(
                f'Media item {media_index + 1} is {kind} and cannot be downloaded as {file_format.upper()}.'
            )
        return media_index, node

    for index, node in enumerate(nodes):
        if (file_format in _VIDEO_FORMATS and node['is_video']) or (
            file_format == _IMAGE_FORMAT and not node['is_video']
        ):
            return index, node

    if file_format in _VIDEO_FORMATS:
        raise ServiceError('This Instagram post does not contain a video.')
    raise ServiceError('This Instagram post does not contain an image.')


def _find_item_file(folder, extension, media_index, is_sidecar):
    """Pick the file produced for a specific carousel slide, or the only match."""
    candidates = []
    for root, _dirs, names in os.walk(folder):
        for name in names:
            if name.lower().endswith('.' + extension.lower()):
                candidates.append(os.path.join(root, name))
    if not candidates:
        return find_downloaded_file(folder, extension)

    if media_index is not None and is_sidecar:
        slide = media_index + 1
        numbered = [
            path for path in candidates
            if re.search(rf'_{slide}\.{extension.lower()}$', os.path.basename(path), re.I)
        ]
        if numbered:
            return max(numbered, key=os.path.getsize)
        candidates.sort(key=lambda path: os.path.basename(path))
        if media_index < len(candidates):
            return candidates[media_index]

    return find_downloaded_file(folder, extension)


def download(url, file_format='mp4', quality=None, title=None, media_index=None):
    url = normalize_url(url)
    file_format = (file_format or 'mp4').lower()
    if file_format in ('jpeg', 'jpg'):
        file_format = _IMAGE_FORMAT
    if file_format not in (_IMAGE_FORMAT, 'mp4', 'mp3'):
        raise ServiceError('Supported formats are jpg, mp4 and mp3.')

    post = _post(url)
    nodes = _media_nodes(post)
    if not nodes:
        raise ServiceError('This Instagram post has no downloadable media.')
    selected_index, _node = _select_node(nodes, file_format, media_index)

    job_id = uuid.uuid4().hex
    folder = os.path.join(ensure_download_dir(), job_id)
    os.makedirs(folder, exist_ok=True)

    previous_directory = os.getcwd()
    download_error = None
    with _DOWNLOAD_LOCK:
        try:
            os.chdir(folder)
            _loader().download_post(post, target=job_id)
        except ServiceError as error:
            download_error = error
        except Exception as error:
            logger.exception('Instagram download failed')
            download_error = _classify_error(error)
        finally:
            # Restore cwd before deleting the folder; Windows cannot remove
            # a directory that is still the process working directory.
            os.chdir(previous_directory)

    if download_error is not None:
        _remove_job(folder)
        raise download_error

    is_sidecar = getattr(post, 'typename', None) == 'GraphSidecar'
    extension = 'mp4' if file_format in ('mp4', 'mp3') else _IMAGE_FORMAT
    try:
        source = _find_item_file(folder, extension, selected_index, is_sidecar)

        if file_format == 'mp3':
            ffmpeg = require_ffmpeg()
            audio_path = os.path.join(folder, 'audio.mp3')
            bitrate = normalize_audio_bitrate(quality)
            command = [
                ffmpeg, '-y', '-i', source, '-vn', '-acodec', 'libmp3lame',
                '-b:a', f'{bitrate}k',
                audio_path,
            ]
            try:
                subprocess.run(command, check=True, capture_output=True, text=True)
            except (subprocess.CalledProcessError, OSError) as error:
                logger.exception('Instagram MP3 conversion failed')
                raise ServiceError(
                    'MP3 conversion failed for this video.',
                    f'FFmpeg error: {error}',
                ) from error
            source = audio_path
            extension = 'mp3'

        label = title or getattr(post, 'shortcode', None) or 'instagram-media'
        if is_sidecar or selected_index > 0:
            label = f'{label} ({selected_index + 1})'
        destination = os.path.join(folder, safe_filename(label, extension))
        if os.path.abspath(source) != os.path.abspath(destination):
            os.replace(source, destination)
        return destination
    except Exception:
        _remove_job(folder)
        raise

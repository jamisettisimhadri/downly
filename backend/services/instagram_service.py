import os
import re
import subprocess
import threading
import uuid

import instaloader

from .common import (
    detect_content_type,
    ensure_download_dir,
    ffmpeg_binary,
    find_downloaded_file,
    format_duration,
    format_views,
    normalize_url,
    safe_filename,
)


# Instaloader sanitizes path separators in its target name, so downloads must
# run from inside the job folder with a plain target. Serialize those jobs to
# keep the process working directory safe.
_DOWNLOAD_LOCK = threading.Lock()


def shortcode_from(url):
    url = normalize_url(url)
    match = re.search(r'/(?:reel|reels|p|tv)/([^/?#]+)', url)
    if not match:
        raise ValueError('This does not look like an Instagram reel, post or video URL.')
    return match.group(1).split('/')[0]


def _loader():
    loader = instaloader.Instaloader(
        download_pictures=False,
        download_videos=True,
        download_video_thumbnails=False,
        download_comments=False,
        save_metadata=False,
        quiet=True,
    )
    username = os.getenv('INSTAGRAM_USERNAME')
    password = os.getenv('INSTAGRAM_PASSWORD')
    if username and password:
        try:
            loader.login(username, password)
        except Exception as error:
            raise RuntimeError(f'Instagram login failed: {error}') from error
    return loader


def _post(url):
    loader = _loader()
    try:
        return instaloader.Post.from_shortcode(loader.context, shortcode_from(url))
    except Exception as error:
        raise RuntimeError(f'Instagram could not read this post: {error}') from error


def get_info(url):
    url = normalize_url(url)
    post = _post(url)

    caption = (post.caption or '').split('\n')[0].strip()
    title = caption or f'Instagram video by @{post.owner_username}'
    has_video = bool(post.is_video)

    return {
        'id': post.shortcode,
        'platform': 'instagram',
        'platformLabel': 'Instagram',
        'type': detect_content_type(url, 'instagram'),
        'title': title[:120],
        'author': f'@{post.owner_username}',
        'duration': format_duration(post.video_duration if has_video else 0),
        'durationSeconds': int(post.video_duration or 0) if has_video else 0,
        'views': format_views(post.video_view_count or post.video_play_count),
        'published': post.date.strftime('%b %Y') if post.date else 'Recently',
        'thumbnail': None,
        'formats': ['mp4', 'mp3'] if has_video else [],
        'qualities': [{'label': 'Original', 'size': '—', 'note': 'Source quality'}] if has_video else [],
        'audioBitrates': [
            {'label': '320 kbps', 'size': '—', 'note': 'Studio'},
            {'label': '192 kbps', 'size': '—', 'note': 'High'},
            {'label': '128 kbps', 'size': '—', 'note': 'Standard'},
        ] if has_video else [],
    }


def download(url, file_format='mp4', quality=None, title=None):
    url = normalize_url(url)
    post = _post(url)
    if not post.is_video:
        raise RuntimeError('This Instagram post does not contain a video.')

    job_id = uuid.uuid4().hex
    folder = os.path.join(ensure_download_dir(), job_id)
    os.makedirs(folder, exist_ok=True)

    previous_directory = os.getcwd()
    with _DOWNLOAD_LOCK:
        try:
            os.chdir(folder)
            _loader().download_post(post, target=job_id)
        except Exception as error:
            raise RuntimeError(f'Instagram download failed: {error}') from error
        finally:
            os.chdir(previous_directory)

    source = find_downloaded_file(folder, 'mp4')

    if file_format == 'mp3':
        ffmpeg = ffmpeg_binary()
        if not ffmpeg:
            raise RuntimeError('MP3 conversion needs FFmpeg, which was not found on this system.')
        audio_path = os.path.join(folder, 'audio.mp3')
        bitrate = re.search(r'(\d{2,4})', quality or '')
        command = [
            ffmpeg, '-y', '-i', source, '-vn', '-acodec', 'libmp3lame',
            '-q:a', '2' if not bitrate else str(max(0, 9 - round(int(bitrate.group(1)) / 40))),
            audio_path,
        ]
        try:
            subprocess.run(command, check=True, capture_output=True, text=True)
        except (subprocess.CalledProcessError, OSError) as error:
            raise RuntimeError(f'Could not extract MP3 audio: {error}') from error
        source = audio_path
        extension = 'mp3'
    else:
        extension = 'mp4'

    destination = os.path.join(folder, safe_filename(title or post.shortcode, extension))
    if os.path.abspath(source) != os.path.abspath(destination):
        os.replace(source, destination)
    return destination

import os
import re
import shutil
from urllib.parse import urlparse

DOWNLOAD_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'downloads'))

YOUTUBE_HOSTS = {'youtube.com', 'www.youtube.com', 'm.youtube.com', 'youtu.be', 'www.youtu.be'}
INSTAGRAM_HOSTS = {'instagram.com', 'www.instagram.com', 'm.instagram.com'}


def ensure_download_dir():
    os.makedirs(DOWNLOAD_DIR, exist_ok=True)
    return DOWNLOAD_DIR


def normalize_url(url):
    value = (url or '').strip()
    if not value:
        raise ValueError('Paste a video URL to continue.')
    if not re.match(r'^https?://', value, re.I):
        value = 'https://' + value
    return value


def detect_platform(url):
    host = (urlparse(normalize_url(url)).hostname or '').lower()
    if host in YOUTUBE_HOSTS or host.endswith('.youtube.com'):
        return 'youtube'
    if host in INSTAGRAM_HOSTS or host.endswith('.instagram.com'):
        return 'instagram'
    raise ValueError('Only Instagram and YouTube links are supported.')


def detect_content_type(url, platform):
    value = normalize_url(url).lower()
    if platform == 'youtube':
        return 'YouTube Shorts' if '/shorts/' in value else 'YouTube Video'
    if '/reel/' in value or '/reels/' in value:
        return 'Instagram Reel'
    if '/tv/' in value:
        return 'Instagram Video'
    if '/p/' in value:
        return 'Instagram Post'
    return 'Instagram Video'


def safe_filename(title, extension):
    clean = re.sub(r'[^\w\s-]', '', title or 'downly-video')
    clean = re.sub(r'\s+', ' ', clean).strip()[:80] or 'downly-video'
    return f'{clean}.{extension}'


def find_downloaded_file(folder, extension):
    files = []
    for root, _dirs, names in os.walk(folder):
        for name in names:
            if name.lower().endswith('.' + extension.lower()):
                files.append(os.path.join(root, name))
    if not files:
        raise RuntimeError(f'The download finished but no .{extension} file was produced.')
    return max(files, key=os.path.getsize)


def ffmpeg_binary():
    candidates = [
        shutil.which('ffmpeg'),
        r'C:\Users\simha\AppData\Local\Microsoft\WinGet\Links\ffmpeg.exe',
        '/usr/bin/ffmpeg',
        '/usr/local/bin/ffmpeg',
    ]
    return next((path for path in candidates if path and os.path.isfile(path)), None)


def format_duration(seconds):
    seconds = int(seconds or 0)
    minutes, remainder = divmod(seconds, 60)
    if minutes >= 60:
        hours, minutes = divmod(minutes, 60)
        return f'{hours}:{minutes:02d}:{remainder:02d}'
    return f'{minutes}:{remainder:02d}'


def format_views(count):
    count = int(count or 0)
    if count >= 1_000_000:
        return f'{count / 1_000_000:.1f}M views'
    if count >= 1_000:
        return f'{count / 1_000:.1f}K views'
    return f'{count:,} views'

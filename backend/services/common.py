import os
import re
import shutil
from urllib.parse import parse_qs, urlparse

from errors import ServiceError

DOWNLOAD_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'downloads'))

# Exact allowlist. Wildcard subdomains are intentionally not accepted so a
# lookalike host cannot be treated as a supported platform.
PLATFORM_HOSTS = {
    'youtube.com': 'youtube',
    'www.youtube.com': 'youtube',
    'm.youtube.com': 'youtube',
    'youtu.be': 'youtube',
    'www.youtu.be': 'youtube',
    'instagram.com': 'instagram',
    'www.instagram.com': 'instagram',
    'm.instagram.com': 'instagram',
}

BLOCKED_HOSTS = {'localhost', '127.0.0.1', '::1', '0.0.0.0'}
MAX_URL_LENGTH = 2048
ANY_SCHEME_RE = re.compile(r'^[a-zA-Z][a-zA-Z0-9+.-]*://')
URL_SCHEME_RE = re.compile(r'^https?://', re.I)
UNSUPPORTED_CHARS_RE = re.compile(r'[\x00-\x1f\x7f\\]')
MEDIA_ID_RE = re.compile(r'^[A-Za-z0-9_-]{3,128}$')
MAX_MEDIA_ITEMS = 20


def ensure_download_dir():
    os.makedirs(DOWNLOAD_DIR, exist_ok=True)
    return DOWNLOAD_DIR


def _parse_video_url(url):
    """Validate and parse a user-supplied URL.

    Returns ``(value, parsed_url, hostname, platform)``. All validation
    errors use ValueError so the API can safely return them as 400 responses.
    """
    if not isinstance(url, str):
        raise ValueError('Paste a valid Instagram or YouTube URL.')

    value = url.strip()
    if not value:
        raise ValueError('Paste a video URL to continue.')
    if len(value) > MAX_URL_LENGTH:
        raise ValueError('That URL is too long. Check it and try again.')
    if UNSUPPORTED_CHARS_RE.search(value):
        raise ValueError('That URL contains unsupported characters.')

    if ANY_SCHEME_RE.match(value) and not URL_SCHEME_RE.match(value):
        raise ValueError('Only http and https links are supported.')
    if not URL_SCHEME_RE.match(value):
        value = 'https://' + value

    try:
        parsed = urlparse(value)
        port = parsed.port
    except ValueError as error:
        raise ValueError('That URL has an invalid port or host.') from error

    if parsed.scheme.lower() not in {'http', 'https'}:
        raise ValueError('Only http and https links are supported.')

    # urlparse exposes credentials separately, but an explicit netloc check
    # also catches empty credentials such as https://@youtube.com/...
    if '@' in parsed.netloc or parsed.username or parsed.password:
        raise ValueError('URLs with embedded credentials are not allowed.')

    host = (parsed.hostname or '').lower()
    if not host or host in BLOCKED_HOSTS:
        raise ValueError('That host is not supported.')
    if port and port not in (80, 443):
        raise ValueError('Unexpected URL port. Use a standard http or https link.')

    platform = PLATFORM_HOSTS.get(host)
    if not platform:
        raise ValueError('Only Instagram and YouTube links are supported.')

    _validate_media_path(platform, parsed, host)
    return value, parsed, host, platform


def _validate_media_path(platform, parsed, host):
    """Reject supported hosts that do not point at a media identifier."""
    path = parsed.path.rstrip('/')
    if platform == 'youtube':
        if path == '/playlist':
            values = parse_qs(parsed.query).get('list') or []
            if not (values and MEDIA_ID_RE.fullmatch(values[0])):
                raise ValueError('We could not find a playlist in that link.')
            return
        candidate = ''
        if path == '/watch':
            values = parse_qs(parsed.query).get('v') or []
            candidate = values[0] if values else ''
        else:
            match = re.match(r'^/(?:shorts|embed|live)/([^/]+)$', path)
            if match:
                candidate = match.group(1)
            elif host in ('youtu.be', 'www.youtu.be'):
                candidate = path.lstrip('/')
        if not MEDIA_ID_RE.fullmatch(candidate):
            raise ValueError('We could not find a video in that link.')
    else:
        match = re.match(r'^/(?:reel|reels|p|tv)/([^/]+)$', path)
        if not match or not MEDIA_ID_RE.fullmatch(match.group(1)):
            raise ValueError('We could not find a post in that link.')


def normalize_url(url):
    """Return a validated URL string with a scheme."""
    value, _parsed, _host, _platform = _parse_video_url(url)
    return value


def detect_platform(url):
    _value, _parsed, _host, platform = _parse_video_url(url)
    return platform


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
    clean = re.sub(r'[<>:"/\\|?*]+', ' ', title or 'downly-video')
    clean = re.sub(r'[^\w\s-]', '', clean)
    clean = re.sub(r'\s+', ' ', clean).strip(' .')[:80] or 'downly-video'
    extension = re.sub(r'[^a-z0-9]', '', (extension or 'bin').lower()) or 'bin'
    return f'{clean}.{extension}'


def find_downloaded_file(folder, extension):
    files = []
    for root, _dirs, names in os.walk(folder):
        for name in names:
            if name.lower().endswith('.' + extension.lower()):
                files.append(os.path.join(root, name))
    if not files:
        raise ServiceError('The download finished but no media file was produced.')
    return max(files, key=os.path.getsize)


def ffmpeg_binary():
    """Return a usable FFmpeg path or None.

    Checks an explicit env var first, then PATH, then common system locations.
    The env var supports FFMPEG_PATH (preferred) and FFMPEG_BINARY (legacy).
    """
    configured = os.getenv('FFMPEG_PATH') or os.getenv('FFMPEG_BINARY')
    candidates = [
        configured,
        shutil.which('ffmpeg'),
        '/usr/bin/ffmpeg',
        '/usr/local/bin/ffmpeg',
        '/opt/homebrew/bin/ffmpeg',
    ]
    for candidate in candidates:
        if not candidate:
            continue
        resolved = shutil.which(candidate) if not os.path.isabs(candidate) else candidate
        if resolved and os.path.isfile(resolved):
            return resolved
    return None


def require_ffmpeg():
    """Return FFmpeg path or raise a safe configuration error."""
    path = ffmpeg_binary()
    if path:
        return path
    raise ServiceError(
        'MP3 conversion is not available because FFmpeg is not installed on the server.',
        'FFmpeg was not found. Set FFMPEG_PATH or install ffmpeg on PATH.',
    )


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


SUPPORTED_AUDIO_BITRATES = {64, 96, 128, 160, 192, 256, 320}
DEFAULT_AUDIO_BITRATE = 192


def normalize_audio_bitrate(value, default: int = DEFAULT_AUDIO_BITRATE) -> int:
    """Return a supported fixed MP3 bitrate in kbps.

    Accepts values like "192", "192kbps", "192.0", 192, or 192.0.
    Unknown or unsupported values fall back to a safe default.
    """
    if value is None or value == '':
        return default

    candidate = value
    if isinstance(value, str):
        match = re.search(r'(\d+(?:\.\d+)?)', value)
        if not match:
            return default
        candidate = match.group(1)

    try:
        bitrate = int(float(candidate))
    except (TypeError, ValueError):
        return default

    if bitrate in SUPPORTED_AUDIO_BITRATES:
        return bitrate

    # Snap nearby values to a supported option to avoid odd encoder settings.
    return min(SUPPORTED_AUDIO_BITRATES, key=lambda option: (abs(option - bitrate), option))

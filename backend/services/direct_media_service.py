import config  # noqa: F401
import logging
import os
import uuid
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from errors import ServiceError

from .common import ensure_download_dir, safe_filename

logger = logging.getLogger('downly')

ALLOWED_CONTENT_TYPES = {
    'video/mp4': 'mp4',
    'video/webm': 'webm',
    'audio/mpeg': 'mp3',
    'audio/mp4': 'm4a',
    'image/jpeg': 'jpg',
    'image/png': 'png',
}
MAX_BYTES = int(os.getenv('DIRECT_DOWNLOAD_MAX_BYTES', str(100 * 1024 * 1024)))  # 100 MB default
TIMEOUT_SECONDS = int(os.getenv('DIRECT_DOWNLOAD_TIMEOUT_SECONDS', '20'))


def _validate_url(url: str) -> str:
    parsed = urlparse((url or '').strip())
    if parsed.scheme not in ('http', 'https'):
        raise ServiceError('Only direct http/https media URLs are allowed.')
    if not parsed.hostname:
        raise ServiceError('Invalid media URL.')
    if parsed.username or parsed.password:
        raise ServiceError('URLs with embedded credentials are not allowed.')
    return parsed.geturl()


def download(url, file_format=None, quality=None, title=None, progress_hook=None, cancel_event=None):
    url = _validate_url(url)
    req = Request(url, headers={'User-Agent': 'Downly/1.3', 'Accept': '*/*'})
    try:
        with urlopen(req, timeout=TIMEOUT_SECONDS) as response:  # nosec - scheme validated; user-provided direct URL by design
            status = getattr(response, 'status', 200)
            content_type = (response.headers.get('Content-Type') or '').split(';', 1)[0].strip().lower()
            if status >= 400:
                logger.warning('direct_download_upstream_error status=%s content_type=%s', status, content_type)
                code = 503 if status in (403, 429) or status >= 500 else 502
                raise ServiceError('The media URL could not be downloaded.', f'Direct URL HTTP {status}', status_code=code)
            if content_type not in ALLOWED_CONTENT_TYPES:
                raise ServiceError('Unsupported media type. Only approved direct media types are allowed.', f'content_type={content_type}')
            length = response.headers.get('Content-Length')
            if length and length.isdigit() and int(length) > MAX_BYTES:
                raise ServiceError('The remote file is too large.')
            ext = ALLOWED_CONTENT_TYPES[content_type]
            folder = os.path.join(ensure_download_dir(), uuid.uuid4().hex)
            os.makedirs(folder, exist_ok=True)
            path = os.path.join(folder, safe_filename(title or 'direct-media', ext))
            total = 0
            with open(path, 'wb') as handle:
                while True:
                    if cancel_event is not None and cancel_event.is_set():
                        raise ServiceError('Download cancelled.', 'Direct download cancelled', status_code=400)
                    chunk = response.read(64 * 1024)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > MAX_BYTES:
                        raise ServiceError('The remote file exceeded the maximum allowed size.')
                    handle.write(chunk)
                    if progress_hook:
                        if length and length.isdigit() and int(length) > 0:
                            progress_hook(min(99, int(total * 100 / int(length))))
            if progress_hook:
                progress_hook(100)
            return path
    except ServiceError:
        raise
    except Exception as error:
        logger.warning('direct_download_failed type=%s', type(error).__name__)
        raise ServiceError('Could not download the direct media URL.', f'Direct download error: {type(error).__name__}') from error

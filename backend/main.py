import asyncio
import config  # noqa: F401  Loads backend/.env before any settings are read.
import logging
import os
import threading
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask

import download_tokens
from errors import ServiceError
from logging_utils import configure_logging, request_id_var
from monitoring import MetricsMiddleware, metrics
from rate_limit import limit_download, limit_info, limiter
from services import cleanup, instagram_service, youtube_service
from services.common import MAX_MEDIA_ITEMS, detect_platform, ffmpeg_binary, normalize_url

configure_logging()
logger = logging.getLogger('downly')
API_VERSION = '1.3.0'


@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        cleanup.cleanup_old_downloads()
    except Exception:
        logger.exception('Startup download cleanup failed')

    try:
        yt = youtube_service.runtime_diagnostics()
        logger.info(
            'startup_diagnostics ffmpeg_available=%s yt_dlp_version=%s js_runtime_available=%s '
            'js_runtimes=%s cookies_configured=%s proxy_configured=%s',
            yt['ffmpeg_available'],
            yt['yt_dlp_version'],
            yt['js_runtime_available'],
            ','.join(yt['js_runtimes_configured']),
            yt['cookies_configured'],
            yt['proxy_configured'],
        )
    except Exception:
        logger.exception('Startup diagnostics failed')

    stop_cleanup = cleanup.start_background_cleanup()
    app.state.stop_cleanup = stop_cleanup
    try:
        yield
    finally:
        stop_cleanup()


app = FastAPI(title='Downly API', version=API_VERSION, lifespan=lifespan)

allowed_hosts = [
    host.strip()
    for host in os.getenv('ALLOWED_HOSTS', '*').split(',')
    if host.strip()
] or ['*']

app.add_middleware(TrustedHostMiddleware, allowed_hosts=allowed_hosts)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        origin.strip()
        for origin in os.getenv(
            'CORS_ORIGINS',
            'http://localhost:5173,http://127.0.0.1:5173',
        ).split(',')
        if origin.strip()
    ],
    allow_credentials=True,
    allow_methods=['*'],
    allow_headers=['*'],
    expose_headers=[
        'Content-Disposition',
        'X-Download-Size',
        'Content-Length',
        'X-Request-Id',
        'Retry-After',
        'X-RateLimit-Limit',
        'X-RateLimit-Remaining',
        'X-RateLimit-Reset',
    ],
)
app.add_middleware(MetricsMiddleware)


@app.middleware('http')
async def request_context_middleware(request: Request, call_next):
    request_id = request.headers.get('x-request-id') or uuid.uuid4().hex[:12]
    request.state.request_id = request_id
    token = request_id_var.set(request_id)
    started = time.perf_counter()
    try:
        response = await call_next(request)
        duration_ms = round((time.perf_counter() - started) * 1000, 2)
        response.headers['X-Request-Id'] = request_id
        logger.info(
            'method=%s path=%s status=%s duration_ms=%s',
            request.method,
            request.url.path,
            response.status_code,
            duration_ms,
        )
        return response
    except Exception:
        logger.exception(
            'Request failed method=%s path=%s',
            request.method,
            request.url.path,
        )
        raise
    finally:
        request_id_var.reset(token)


class DownloadRequest(BaseModel):
    url: str = Field(..., max_length=2048)
    format: Literal['mp4', 'mp3', 'jpg'] = 'mp4'
    quality: str | None = Field(default=None, max_length=40)
    title: str | None = Field(default=None, max_length=120)
    videoId: str | None = Field(default=None, max_length=120)
    mediaIndex: int | None = Field(default=None, ge=0, le=MAX_MEDIA_ITEMS - 1)


@app.exception_handler(RequestValidationError)
async def validation_error_handler(_request: Request, _error: RequestValidationError):
    return JSONResponse(
        status_code=400,
        content={'detail': 'Invalid request. Check the URL and download options.'},
    )


@app.exception_handler(Exception)
async def unexpected_error_handler(request: Request, error: Exception):
    request_id = getattr(request.state, 'request_id', '-')
    logger.exception('Unhandled API error request_id=%s type=%s', request_id, type(error).__name__)
    return JSONResponse(
        status_code=500,
        content={'detail': 'An unexpected server error occurred. Please try again.'},
    )


def _service_for(url):
    platform = detect_platform(url)
    return (instagram_service if platform == 'instagram' else youtube_service), platform


def _public_error(error: Exception, action: str) -> HTTPException:
    if isinstance(error, ValueError):
        return HTTPException(status_code=400, detail=str(error))
    if isinstance(error, ServiceError):
        error.log(action)
        return HTTPException(status_code=502, detail=error.public_message)

    logger.exception('Unexpected error during %s: %s', action, type(error).__name__)
    return HTTPException(
        status_code=502,
        detail='The request could not be completed. Please try again later.',
    )


def _progress_logger():
    """Log coarse download milestones without exposing paths or internals."""
    last = {'milestone': 0}

    def hook(percent):
        milestone = (int(percent) // 25) * 25
        if milestone > last['milestone']:
            last['milestone'] = milestone
            logger.info('youtube_download_progress percent=%s', milestone)

    return hook


def _prepare_download(url, file_format, quality, title, media_index=None):
    file_format = (file_format or 'mp4').lower()
    if file_format not in ('mp4', 'mp3', 'jpg'):
        raise HTTPException(status_code=400, detail='Supported formats are jpg, mp4 and mp3.')

    try:
        url = normalize_url(url)
        service, platform = _service_for(url)
        extra = {'media_index': media_index} if media_index is not None else {}
        path = service.download(url, file_format, quality, title, **extra)
    except Exception as error:
        raise _public_error(error, 'download') from error

    if not os.path.isfile(path):
        logger.error('Download service returned a missing file name=%s', os.path.basename(str(path)))
        raise HTTPException(
            status_code=502,
            detail='The download finished but the file is no longer available.',
        )

    try:
        size = os.path.getsize(path)
        media_type = {
            'mp4': 'video/mp4',
            'mp3': 'audio/mpeg',
            'jpg': 'image/jpeg',
        }[file_format]
        token_entry = download_tokens.create(path, os.path.basename(path), media_type, size)
    except ServiceError as error:
        cleanup._delete(os.path.dirname(path))
        raise _public_error(error, 'download token') from error
    except Exception:
        cleanup._delete(os.path.dirname(path))
        raise

    try:
        cleanup.cleanup_old_downloads()
    except Exception:
        logger.exception('On-demand download cleanup failed')

    logger.info(
        'download_ready platform=%s format=%s size_bytes=%s file=%s',
        platform,
        file_format,
        size,
        os.path.basename(path),
    )
    return token_entry


def _file_response_for_path(path: str, file_name: str, media_type: str):
    cleanup.mark_active(path)
    try:
        size = os.path.getsize(path)
    except Exception:
        cleanup.unmark_active(path)
        raise
    return FileResponse(
        path,
        filename=file_name,
        media_type=media_type,
        headers={
            'X-Download-Size': str(size),
            'Cache-Control': 'no-store',
        },
        background=BackgroundTask(cleanup.unmark_active, path),
    )


@app.get('/api/health')
def health():
    yt = youtube_service.runtime_diagnostics()
    return {
        'status': 'ok',
        'service': 'Downly API',
        'version': API_VERSION,
        'timestamp': datetime.now(timezone.utc).isoformat(),
        'ffmpegAvailable': bool(ffmpeg_binary()),
        'youtube': {
            'ytDlpVersion': yt['yt_dlp_version'],
            'jsRuntimeAvailable': yt['js_runtime_available'],
            'jsRuntimesConfigured': yt['js_runtimes_configured'],
            'cookiesConfigured': yt['cookies_configured'],
            'proxyConfigured': yt['proxy_configured'],
        },
        'storage': cleanup.snapshot(),
        'downloads': download_tokens.snapshot(),
    }


@app.get('/api/metrics')
def monitoring_metrics(request: Request):
    token = os.getenv('METRICS_TOKEN')
    if token and request.headers.get('x-metrics-token') != token:
        raise HTTPException(status_code=401, detail='Metrics access denied.')

    return {
        'service': 'Downly API',
        'timestamp': datetime.now(timezone.utc).isoformat(),
        'requests': metrics.snapshot(),
        'rateLimit': limiter.snapshot(),
        'storage': cleanup.snapshot(),
        'downloads': download_tokens.snapshot(),
    }


@app.get('/api/videos/info', dependencies=[Depends(limit_info)])
def video_info(url: str):
    try:
        url = normalize_url(url)
        service, platform = _service_for(url)
        info = service.get_info(url)
        info['sourceUrl'] = url
        logger.info('video_info_ok platform=%s has_formats=%s', platform, bool(info.get('formats')))
        return info
    except Exception as error:
        raise _public_error(error, 'video info lookup') from error


async def _watch_client_disconnect(http_request: Request, cancel_event: threading.Event):
    while not cancel_event.is_set():
        try:
            if await http_request.is_disconnected():
                cancel_event.set()
                return
        except RuntimeError:
            return
        await asyncio.sleep(0.2)


@app.post('/api/downloads', dependencies=[Depends(limit_download)])
async def create_download(request: DownloadRequest, http_request: Request):
    cancel_event = threading.Event()
    watcher = asyncio.create_task(_watch_client_disconnect(http_request, cancel_event))
    try:
        with youtube_service.request_context(
            progress_hook=_progress_logger(),
            cancel_event=cancel_event,
        ):
            token_entry = await asyncio.to_thread(
                _prepare_download,
                request.url,
                request.format,
                request.quality,
                request.title,
                media_index=request.mediaIndex,
            )
    finally:
        cancel_event.set()
        await watcher
    download_id = token_entry['token']
    return {
        'downloadId': download_id,
        'fileName': token_entry['fileName'],
        'sizeBytes': token_entry['size'],
        'format': (request.format or 'mp4').lower(),
        'quality': request.quality,
        'downloadUrl': f'/api/downloads/{download_id}',
        'expiresAt': datetime.fromtimestamp(token_entry['expiresAt'], tz=timezone.utc).isoformat(),
    }


@app.get('/api/downloads/{download_id}', dependencies=[Depends(limit_download)])
def stream_download(download_id: str):
    token_entry = download_tokens.get(download_id)
    if not token_entry:
        raise HTTPException(
            status_code=404,
            detail='Download link expired or not found. Please start the download again.',
        )
    return _file_response_for_path(token_entry['path'], token_entry['fileName'], token_entry['mediaType'])


@app.get('/api/download', dependencies=[Depends(limit_download)])
def download_video_direct(
    url: str = Query(..., max_length=2048),
    format: Literal['mp4', 'mp3', 'jpg'] = 'mp4',
    quality: str | None = Query(default=None, max_length=40),
    title: str | None = Query(default=None, max_length=120),
    mediaIndex: int | None = Query(default=None, ge=0, le=MAX_MEDIA_ITEMS - 1),
):
    """Legacy direct link: downloads and streams immediately."""
    with youtube_service.request_context(progress_hook=_progress_logger()):
        token_entry = _prepare_download(url, format, quality, title, media_index=mediaIndex)
    return _file_response_for_path(token_entry['path'], token_entry['fileName'], token_entry['mediaType'])

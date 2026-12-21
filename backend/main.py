import os

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel

from services.common import detect_platform, normalize_url
from services import instagram_service, youtube_service

app = FastAPI(title='Downly API', version='1.0.0')

ALLOWED_ORIGINS = [
    origin.strip()
    for origin in os.getenv(
        'CORS_ORIGINS',
        'http://localhost:5173,http://127.0.0.1:5173',
    ).split(',')
    if origin.strip()
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=['*'],
    allow_headers=['*'],
    expose_headers=['Content-Disposition', 'X-Download-Size', 'Content-Length'],
)


class DownloadRequest(BaseModel):
    url: str
    format: str = 'mp4'
    quality: str | None = None
    title: str | None = None
    videoId: str | None = None


def _service_for(url):
    platform = detect_platform(url)
    return instagram_service if platform == 'instagram' else youtube_service, platform


def _build_download_response(url, file_format, quality, title):
    file_format = (file_format or 'mp4').lower()
    if file_format not in ('mp4', 'mp3'):
        raise HTTPException(status_code=400, detail='Supported formats are mp4 and mp3.')

    try:
        url = normalize_url(url)
        service, _platform = _service_for(url)
        path = service.download(
            url,
            file_format=file_format,
            quality=quality,
            title=title,
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except Exception as error:
        raise HTTPException(status_code=502, detail=str(error)) from error

    media_type = 'video/mp4' if file_format == 'mp4' else 'audio/mpeg'
    return FileResponse(
        path,
        filename=os.path.basename(path),
        media_type=media_type,
        headers={'X-Download-Size': str(os.path.getsize(path))},
    )


@app.get('/api/health')
def health():
    return {'status': 'ok', 'service': 'Downly API'}


@app.get('/api/videos/info')
def video_info(url: str):
    try:
        url = normalize_url(url)
        service, _platform = _service_for(url)
        info = service.get_info(url)
        info['sourceUrl'] = url
        return info
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except Exception as error:
        raise HTTPException(status_code=502, detail=str(error)) from error


@app.post('/api/downloads')
def download_video(request: DownloadRequest):
    return _build_download_response(
        request.url,
        request.format,
        request.quality,
        request.title,
    )


@app.get('/api/download')
def download_video_direct(
    url: str,
    format: str = 'mp4',
    quality: str | None = None,
    title: str | None = None,
):
    """Direct link used as a fallback when a browser blocks blob downloads."""
    return _build_download_response(url, format, quality, title)

from pathlib import Path
from urllib.parse import unquote

from errors import ServiceError
from rate_limit import limiter as app_limiter
from services import common, instagram_service, youtube_service

VALID_YOUTUBE_URL = 'https://www.youtube.com/watch?v=dQw4w9WgXcQ'
VALID_INSTAGRAM_URL = 'https://www.instagram.com/reel/ABC123/'


def test_health_is_public_and_reports_version(client):
    response = client.get('/api/health')

    assert response.status_code == 200
    body = response.json()
    assert body['status'] == 'ok'
    assert body['service'] == 'Downly API'
    assert body['version'] == '1.3.0'
    assert 'ffmpegAvailable' in body
    assert 'activeTokens' in body['downloads']
    assert 'storage' in body


def test_request_id_header_is_returned(client):
    response = client.get('/api/health', headers={'x-request-id': 'trace-123'})

    assert response.headers['x-request-id'] == 'trace-123'


def test_info_endpoint_rejects_url_credentials(client):
    response = client.get(
        '/api/videos/info',
        params={'url': 'https://user:pass@youtube.com/watch?v=abc'},
    )

    assert response.status_code == 400
    assert 'credentials' in response.json()['detail'].lower()


def test_info_endpoint_rejects_unexpected_hosts(client):
    response = client.get(
        '/api/videos/info',
        params={'url': 'https://evil-youtube.com/watch?v=abc'},
    )

    assert response.status_code == 400
    assert 'supported' in response.json()['detail'].lower()


def test_info_endpoint_returns_normalized_source_url(client, monkeypatch):
    seen = {}

    def fake_get_info(url):
        seen['url'] = url
        return {'platform': 'youtube', 'title': 'Sample', 'formats': ['mp4']}

    monkeypatch.setattr(youtube_service, 'get_info', fake_get_info)

    response = client.get('/api/videos/info', params={'url': 'youtu.be/abc'})

    assert response.status_code == 200
    assert seen['url'] == 'https://youtu.be/abc'
    assert response.json()['sourceUrl'] == 'https://youtu.be/abc'


def test_info_returns_image_only_formats_for_instagram_photo(client, monkeypatch):
    monkeypatch.setattr(
        instagram_service,
        'get_info',
        lambda _url: {
            'platform': 'instagram',
            'title': 'Photo',
            'formats': ['jpg'],
            'qualities': [],
            'audioBitrates': [],
            'mediaItems': [{'index': 0, 'kind': 'image', 'formats': ['jpg']}],
        },
    )

    response = client.get('/api/videos/info', params={'url': VALID_INSTAGRAM_URL})

    assert response.status_code == 200
    body = response.json()
    assert body['formats'] == ['jpg']
    assert body['qualities'] == []
    assert body['audioBitrates'] == []
    assert body['mediaItems'][0]['formats'] == ['jpg']


def test_download_returns_short_lived_token_then_streams_file(client, monkeypatch):
    def write_download(_url, file_format='mp4', quality=None, title=None):
        path = Path(common.DOWNLOAD_DIR) / common.safe_filename(title, file_format)
        path.write_bytes(b'x' * 1024)
        return str(path)

    monkeypatch.setattr(youtube_service, 'download', write_download)

    created = client.post(
        '/api/downloads',
        json={
            'url': VALID_YOUTUBE_URL,
            'format': 'mp4',
            'quality': '720p',
            'title': 'A/B: Test?',
        },
    )

    assert created.status_code == 200
    payload = created.json()
    assert payload['fileName'] == 'A B Test.mp4'
    assert payload['sizeBytes'] == 1024
    assert payload['downloadUrl'].startswith('/api/downloads/')
    assert 'expiresAt' in payload

    streamed = client.get(payload['downloadUrl'])

    assert streamed.status_code == 200
    assert streamed.content == b'x' * 1024
    assert streamed.headers['x-download-size'] == '1024'
    assert streamed.headers['cache-control'] == 'no-store'
    assert 'A B Test.mp4' in unquote(streamed.headers['content-disposition'])


def test_download_token_cannot_be_reused_for_arbitrary_paths(client):
    assert client.get('/api/downloads/not-a-real-token').status_code == 404
    assert client.get('/api/downloads/..%2F..%2Fsecret').status_code in (404, 422)


def test_direct_download_fallback_works(client, monkeypatch):
    def write_download(_url, file_format='mp4', quality=None, title=None):
        path = Path(common.DOWNLOAD_DIR) / f'fallback.{file_format}'
        path.write_bytes(b'audio-data')
        return str(path)

    monkeypatch.setattr(youtube_service, 'download', write_download)

    response = client.get(
        '/api/download',
        params={'url': VALID_YOUTUBE_URL, 'format': 'mp3', 'title': 'Clip'},
    )

    assert response.status_code == 200
    assert response.content == b'audio-data'
    assert response.headers['content-type'].startswith('audio/mpeg')


def test_download_rejects_invalid_format_for_image_only_instagram_post(client, monkeypatch):
    monkeypatch.setattr(
        instagram_service,
        'download',
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            ServiceError('Media item 1 is an image and cannot be downloaded as MP4.')
        ),
    )

    response = client.post('/api/downloads', json={'url': VALID_INSTAGRAM_URL, 'format': 'mp4'})

    assert response.status_code == 502
    assert 'cannot be downloaded as MP4' in response.json()['detail']


def test_download_does_not_expose_internal_service_details(client, monkeypatch):
    def failing_download(*_args, **_kwargs):
        raise ServiceError('Safe public message.', 'SECRET traceback detail')

    monkeypatch.setattr(youtube_service, 'download', failing_download)

    response = client.post('/api/downloads', json={'url': VALID_YOUTUBE_URL})

    assert response.status_code == 502
    assert response.json()['detail'] == 'Safe public message.'
    assert 'SECRET' not in response.text


def test_download_does_not_expose_raw_exception_details(client, monkeypatch):
    def failing_download(*_args, **_kwargs):
        raise RuntimeError('SECRET internal path /srv/private')

    monkeypatch.setattr(youtube_service, 'download', failing_download)

    response = client.post('/api/downloads', json={'url': VALID_YOUTUBE_URL})

    assert response.status_code == 502
    assert 'SECRET' not in response.text
    assert '/srv/private' not in response.text


def test_info_rate_limit_returns_429(client, monkeypatch):
    app_limiter.info_limit = 1
    monkeypatch.setattr(youtube_service, 'get_info', lambda _url: {'title': 'Sample'})

    first = client.get('/api/videos/info', params={'url': VALID_YOUTUBE_URL})
    second = client.get('/api/videos/info', params={'url': VALID_YOUTUBE_URL})

    assert first.status_code == 200
    assert 'x-ratelimit-limit' in first.headers
    assert second.status_code == 429
    assert 'wait' in second.json()['detail'].lower()
    assert int(second.headers['retry-after']) >= 1


def test_download_rate_limit_returns_429(client, monkeypatch):
    app_limiter.download_limit = 1
    monkeypatch.setattr(
        youtube_service,
        'download',
        lambda *_args, **_kwargs: str(Path(common.DOWNLOAD_DIR) / 'ok.mp4'),
    )
    (Path(common.DOWNLOAD_DIR) / 'ok.mp4').write_bytes(b'ok')

    first = client.post('/api/downloads', json={'url': VALID_YOUTUBE_URL})
    second = client.post('/api/downloads', json={'url': VALID_YOUTUBE_URL})

    assert first.status_code == 200
    assert second.status_code == 429
    assert int(second.headers['retry-after']) >= 1


def test_rate_limit_headers_are_exposed(client, monkeypatch):
    monkeypatch.setattr(youtube_service, 'get_info', lambda _url: {'title': 'Sample'})

    response = client.get('/api/videos/info', params={'url': VALID_YOUTUBE_URL})

    assert 'x-ratelimit-limit' in response.headers
    assert 'x-ratelimit-remaining' in response.headers
    assert 'x-ratelimit-reset' in response.headers


def test_metrics_endpoint_reports_aggregate_counts(client):
    client.get('/api/health')

    response = client.get('/api/metrics')

    assert response.status_code == 200
    body = response.json()
    assert body['requests']['requests'] >= 1
    assert 'GET /api/health' in body['requests']['byPath']
    assert 'rateLimit' in body
    assert 'storage' in body


def test_metrics_endpoint_can_be_protected(client, monkeypatch):
    monkeypatch.setenv('METRICS_TOKEN', 'secret-token')

    denied = client.get('/api/metrics')
    allowed = client.get('/api/metrics', headers={'x-metrics-token': 'secret-token'})

    assert denied.status_code == 401
    assert allowed.status_code == 200


def test_invalid_format_returns_sanitized_validation_error(client):
    response = client.post(
        '/api/downloads',
        json={'url': VALID_YOUTUBE_URL, 'format': 'exe'},
    )

    assert response.status_code == 400
    assert response.json()['detail'] == 'Invalid request. Check the URL and download options.'

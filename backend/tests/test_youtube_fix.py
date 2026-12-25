"""Tests for YouTube metadata-only mode (no server-side YouTube media download)."""

import json
import os
from urllib.error import HTTPError

import pytest

from errors import ServiceError
from services import youtube_service


class FakeResponse:
    def __init__(self, payload, status=200):
        self._payload = payload
        self.status = status

    def read(self):
        return json.dumps(self._payload).encode('utf-8')

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


def test_get_info_uses_youtube_data_api_and_returns_embed(monkeypatch):
    monkeypatch.setenv('YOUTUBE_API_KEY', 'test-key')

    calls = []

    def fake_urlopen(request, timeout=10):
        calls.append((request.full_url, timeout))
        return FakeResponse({
            'items': [{
                'id': 'jNQXAC9IVRw',
                'snippet': {
                    'title': 'Me at the zoo',
                    'channelTitle': 'jawed',
                    'publishedAt': '2005-04-24T03:31:52Z',
                    'thumbnails': {'high': {'url': 'https://img.test/high.jpg'}},
                },
                'contentDetails': {'duration': 'PT19S'},
                'statistics': {'viewCount': '12345'},
            }]
        })

    monkeypatch.setattr(youtube_service, 'urlopen', fake_urlopen)

    info = youtube_service.get_info('https://www.youtube.com/watch?v=jNQXAC9IVRw')

    assert info['id'] == 'jNQXAC9IVRw'
    assert info['title'] == 'Me at the zoo'
    assert info['author'] == 'jawed'
    assert info['thumbnail'] == 'https://img.test/high.jpg'
    assert info['duration'] == '0:19'
    assert info['embedUrl'] == 'https://www.youtube.com/embed/jNQXAC9IVRw'
    assert info['formats'] == []
    assert info['qualities'] == []
    assert 'youtube/v3/videos' in calls[0][0]
    assert 'key=test-key' in calls[0][0]


def test_get_info_missing_api_key_returns_clear_error(monkeypatch):
    monkeypatch.delenv('YOUTUBE_API_KEY', raising=False)
    with pytest.raises(ServiceError) as exc:
        youtube_service.get_info('https://www.youtube.com/watch?v=jNQXAC9IVRw')
    assert exc.value.status_code == 502
    assert 'not configured' in exc.value.public_message.lower()


def test_get_info_retries_429_then_503(monkeypatch):
    monkeypatch.setenv('YOUTUBE_API_KEY', 'test-key')
    sleeps = []
    attempts = {'count': 0}

    def fake_sleep(value):
        sleeps.append(value)

    def fake_urlopen(request, timeout=10):
        attempts['count'] += 1
        raise HTTPError(request.full_url, 429, 'Too Many Requests', hdrs=None, fp=None)

    monkeypatch.setattr(youtube_service, 'urlopen', fake_urlopen)
    monkeypatch.setattr(youtube_service.time, 'sleep', fake_sleep)

    with pytest.raises(ServiceError) as exc:
        youtube_service.get_info('https://www.youtube.com/watch?v=jNQXAC9IVRw')

    assert attempts['count'] == 3  # 1 initial + 2 retries max
    assert sleeps == [1.0, 2.0]
    assert exc.value.status_code == 503
    assert '429' in exc.value.public_message


def test_get_info_403_returns_503(monkeypatch):
    monkeypatch.setenv('YOUTUBE_API_KEY', 'test-key')
    monkeypatch.setattr(youtube_service.time, 'sleep', lambda *_: None)

    def fake_urlopen(request, timeout=10):
        raise HTTPError(request.full_url, 403, 'Forbidden', hdrs=None, fp=None)

    monkeypatch.setattr(youtube_service, 'urlopen', fake_urlopen)

    with pytest.raises(ServiceError) as exc:
        youtube_service.get_info('https://www.youtube.com/watch?v=jNQXAC9IVRw')

    assert exc.value.status_code == 503
    assert '403' in exc.value.public_message


def test_get_info_unavailable_video(monkeypatch):
    monkeypatch.setenv('YOUTUBE_API_KEY', 'test-key')
    monkeypatch.setattr(youtube_service, 'urlopen', lambda request, timeout=10: FakeResponse({'items': []}))

    with pytest.raises(ServiceError) as exc:
        youtube_service.get_info('https://www.youtube.com/watch?v=jNQXAC9IVRw')

    assert 'unavailable' in exc.value.public_message.lower()


def test_youtube_download_is_disabled():
    with pytest.raises(ServiceError) as exc:
        youtube_service.download('https://www.youtube.com/watch?v=jNQXAC9IVRw', 'mp4')
    assert exc.value.status_code == 503
    assert 'does not download youtube media' in exc.value.public_message.lower()


def test_invalid_youtube_url_rejected(monkeypatch):
    monkeypatch.setenv('YOUTUBE_API_KEY', 'test-key')
    with pytest.raises((ServiceError, ValueError)):
        youtube_service.get_info('https://www.youtube.com/watch?v=not valid')


def test_api_returns_503_for_youtube_download(client):
    response = client.post('/api/downloads', json={
        'url': 'https://www.youtube.com/watch?v=jNQXAC9IVRw',
        'format': 'mp4',
    })
    assert response.status_code == 503
    assert 'does not download youtube media' in response.json()['detail'].lower()


@pytest.mark.live
def test_live_youtube_metadata_optional():
    """Optional live test. Requires YOUTUBE_API_KEY and network access."""
    if os.getenv('RUN_LIVE_YOUTUBE_TESTS') != '1':
        pytest.skip('Set RUN_LIVE_YOUTUBE_TESTS=1 to run live YouTube metadata test')
    if not os.getenv('YOUTUBE_API_KEY'):
        pytest.skip('YOUTUBE_API_KEY is required for live YouTube metadata test')
    info = youtube_service.get_info('https://www.youtube.com/watch?v=jNQXAC9IVRw')
    assert info['id'] == 'jNQXAC9IVRw'
    assert info['embedUrl'].endswith('/jNQXAC9IVRw')

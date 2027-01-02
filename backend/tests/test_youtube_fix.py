"""Regression coverage for the YouTube backend verification fix.

Offline tests replace yt-dlp with deterministic fakes. Live checks can be run
explicitly with ``RUN_LIVE_YOUTUBE_TESTS=1 python -m pytest -q -m live``.
"""

import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest

from errors import ServiceError
from services import common, youtube_service

YOUTUBE_URL = 'https://www.youtube.com/watch?v=jNQXAC9IVRw'
SHORTS_URL = 'https://www.youtube.com/shorts/J9OD_v3tduY'
PLAYLIST_URL = 'https://www.youtube.com/playlist?list=PLrEnWoR732-BHrPp_Pm8_VleD68f9s14-'

pytestmark = pytest.mark.filterwarnings('ignore::pytest.PytestUnhandledThreadExceptionWarning')


class CountingYoutubeDL:
    """Records options and raises configured errors per attempt."""

    calls = []
    errors = None
    info = None
    progress_events = None

    def __init__(self, options):
        self.options = options
        CountingYoutubeDL.calls.append(options)

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def extract_info(self, url, download=False):
        assert download is False
        index = len(CountingYoutubeDL.calls) - 1
        errors = CountingYoutubeDL.errors or []
        if index < len(errors) and errors[index] is not None:
            raise errors[index]
        return CountingYoutubeDL.info

    def download(self, _urls):
        for hook in self.options.get('progress_hooks', []):
            for event in CountingYoutubeDL.progress_events or []:
                hook(event)
        outtmpl = self.options['outtmpl']
        ext = 'mp3' if self.options.get('postprocessors') else 'mp4'
        target = outtmpl.replace('%(id)s', 'testid').replace('%(ext)s', ext)
        with open(target, 'wb') as handle:
            handle.write(b'media')


def _fake_ytdlp(monkeypatch, errors=None, info=None, progress_events=None):
    CountingYoutubeDL.calls = []
    CountingYoutubeDL.errors = errors or []
    CountingYoutubeDL.info = info or {
        'id': 'testid',
        'title': 'Live public video',
        'channel': 'Channel',
        'duration': 19,
        'view_count': 1000,
        'upload_date': '20050423',
        'thumbnail': 'https://example.com/thumb.jpg',
        'width': 1920,
        'height': 1080,
        'formats': [
            {'height': 1080, 'vcodec': 'avc1', 'width': 1920},
            {'height': 720, 'vcodec': 'avc1', 'width': 1280},
            {'height': 360, 'vcodec': 'avc1', 'width': 640},
            {'vcodec': 'none', 'abr': 192.0},
            {'vcodec': 'none', 'abr': 128.0},
        ],
    }
    CountingYoutubeDL.progress_events = progress_events
    monkeypatch.setattr(youtube_service.yt_dlp, 'YoutubeDL', CountingYoutubeDL)


@pytest.mark.parametrize(
    ('detail', 'expected'),
    [
        ("ERROR: Sign in to confirm you're not a bot",
         'YouTube temporarily restricted downloads from this server (bot verification). Please try again later.'),
        ('ERROR: HTTP Error 403: Forbidden',
         'YouTube temporarily restricted downloads from this server (bot verification). Please try again later.'),
        ('ERROR: HTTP Error 429: Too Many Requests',
         'YouTube is rate-limiting this server right now. Wait a few minutes and try again.'),
        ('ERROR: Sign in to verify your age', 'This video requires authentication.'),
        ('ERROR: Private video', 'This video requires authentication.'),
        ('ERROR: Video unavailable', 'This video is unavailable.'),
        ('ERROR: requested format is not available',
         'This YouTube video has no downloadable format in the requested quality. Try another quality or format.'),
        ('ERROR: unable to resolve www.youtube.com', 'Network connection failed.'),
        ('ERROR: connection timed out', 'Network connection failed.'),
        ('YouTube download cancelled by client', 'Download cancelled.'),
    ],
)
def test_error_classification_returns_safe_public_messages(detail, expected):
    error = youtube_service._classify_error(detail)
    assert error.public_message == expected
    if detail != 'YouTube download cancelled by client':
        assert detail not in error.public_message
    assert '/app/' not in error.public_message
    assert 'cookie' not in error.public_message.lower()


def test_base_options_use_supported_clients_and_js_runtimes(monkeypatch, tmp_path):
    monkeypatch.delenv('YOUTUBE_COOKIES_FILE', raising=False)
    monkeypatch.setenv('YOUTUBE_JS_RUNTIMES', 'node')
    monkeypatch.setenv('YOUTUBE_REQUEST_DELAY', '1.0')
    monkeypatch.setenv('YOUTUBE_MAX_CONCURRENT_DOWNLOADS', '2')
    monkeypatch.setenv('YOUTUBE_MAX_RETRIES', '2')

    options = youtube_service._base_options(['web_embedded', 'mweb'], playlist=True)

    assert options['extractor_args']['youtube']['player_client'] == ['web_embedded', 'mweb']
    assert options['js_runtimes'] == {'node': {}}
    assert options['noplaylist'] is False
    assert options['playlistend'] == 1
    assert options['retries'] == 2
    assert options['extractor_retries'] == 0
    assert 'cookiefile' not in options
    assert 'cookiesfrombrowser' not in options

    cookie_file = tmp_path / 'youtube.txt'
    cookie_file.write_text('# Netscape HTTP Cookie File\n')
    monkeypatch.setenv('YOUTUBE_COOKIES_FILE', str(cookie_file))
    assert youtube_service._base_options()['cookiefile'] == str(cookie_file)


def test_bot_verification_retries_once_then_stops(monkeypatch):
    bot_error = RuntimeError("ERROR: [youtube] abc: Sign in to confirm you're not a bot")
    _fake_ytdlp(monkeypatch, errors=[bot_error, bot_error, bot_error])

    with pytest.raises(ServiceError, match='temporarily restricted'):
        youtube_service.get_info(YOUTUBE_URL)

    assert len(CountingYoutubeDL.calls) == 2


def test_http_429_retries_are_bounded(monkeypatch):
    rate_error = RuntimeError('ERROR: HTTP Error 429: Too Many Requests')
    _fake_ytdlp(monkeypatch, errors=[rate_error, rate_error, rate_error, rate_error])
    monkeypatch.setenv('YOUTUBE_MAX_RETRIES', '2')
    monkeypatch.setenv('YOUTUBE_RETRY_BACKOFF', '0')

    with pytest.raises(ServiceError, match='rate-limiting'):
        youtube_service.get_info(YOUTUBE_URL)

    assert len(CountingYoutubeDL.calls) == 3


def test_unavailable_video_fails_fast_without_retry(monkeypatch):
    _fake_ytdlp(monkeypatch, errors=[RuntimeError('ERROR: Video unavailable')])

    with pytest.raises(ServiceError, match='This video is unavailable.'):
        youtube_service.get_info(YOUTUBE_URL)

    assert len(CountingYoutubeDL.calls) == 1


def test_cancellation_stops_before_and_during_download(monkeypatch, tmp_path):
    monkeypatch.setattr(common, 'DOWNLOAD_DIR', str(tmp_path))
    cancel_event = threading.Event()
    cancel_event.set()

    with pytest.raises(ServiceError, match='Download cancelled'):
        youtube_service.get_info(YOUTUBE_URL, cancel_event=cancel_event)
    with pytest.raises(ServiceError, match='Download cancelled'):
        youtube_service.download(YOUTUBE_URL, cancel_event=cancel_event)
    assert list(tmp_path.iterdir()) == []

    cancel_event.clear()
    _fake_ytdlp(
        monkeypatch,
        progress_events=[
            {'status': 'downloading', 'downloaded_bytes': 10, 'total_bytes': 100},
            {'status': 'downloading', 'downloaded_bytes': 100, 'total_bytes': 100},
        ],
    )
    progress = []

    def cancel_at_half(percent):
        progress.append(percent)
        if percent >= 50:
            cancel_event.set()

    with pytest.raises(ServiceError, match='Download cancelled'):
        youtube_service.download(
            YOUTUBE_URL,
            progress_hook=cancel_at_half,
            cancel_event=cancel_event,
        )

    assert progress == [10, 95]
    assert list(tmp_path.iterdir()) == []


def test_download_progress_reports_through_ytdlp_hook(monkeypatch, tmp_path):
    monkeypatch.setattr(common, 'DOWNLOAD_DIR', str(tmp_path))
    monkeypatch.setattr(youtube_service, 'ffmpeg_binary', lambda: '/usr/bin/ffmpeg')
    _fake_ytdlp(
        monkeypatch,
        progress_events=[
            {'status': 'downloading', 'downloaded_bytes': 25, 'total_bytes': 100},
            {'status': 'downloading', 'downloaded_bytes': 75, 'total_bytes': 100},
            {'status': 'postprocessing'},
            {'status': 'finished'},
        ],
    )
    progress = []
    path = youtube_service.download(
        YOUTUBE_URL,
        file_format='mp4',
        quality='720p',
        title='Sample',
        progress_hook=progress.append,
    )

    assert progress == [25, 75, 97, 99]
    assert os.path.isfile(path)
    options = CountingYoutubeDL.calls[-1]
    assert options['format'].startswith('bestvideo[height<=720]+bestaudio')
    assert options['merge_output_format'] == 'mp4'
    assert options['progress_hooks']


@pytest.mark.parametrize(
    ('file_format', 'quality', 'expected_fragment'),
    [
        ('mp4', '360p', 'bestvideo[height<=360]+bestaudio'),
        ('mp4', '1080p', 'bestvideo[height<=1080]+bestaudio'),
        ('mp3', '192 kbps', 'bestaudio/best'),
    ],
)
def test_quality_and_audio_bitrate_selection(monkeypatch, tmp_path, file_format, quality, expected_fragment):
    monkeypatch.setattr(common, 'DOWNLOAD_DIR', str(tmp_path))
    monkeypatch.setattr(youtube_service, 'ffmpeg_binary', lambda: '/usr/bin/ffmpeg')
    monkeypatch.setattr(youtube_service, 'require_ffmpeg', lambda: '/usr/bin/ffmpeg')
    _fake_ytdlp(monkeypatch)

    path = youtube_service.download(YOUTUBE_URL, file_format=file_format, quality=quality, title='Clip')

    options = CountingYoutubeDL.calls[-1]
    assert expected_fragment in options['format']
    if file_format == 'mp3':
        assert options['postprocessors'][0]['preferredquality'] == '192'
        assert path.endswith('Clip.mp3')
    else:
        assert path.endswith('Clip.mp4')


def test_playlist_url_exposes_first_public_item_and_downloads_single_file(monkeypatch, tmp_path):
    monkeypatch.setattr(common, 'DOWNLOAD_DIR', str(tmp_path))
    monkeypatch.setattr(youtube_service, 'ffmpeg_binary', lambda: '/usr/bin/ffmpeg')
    entry = CountingYoutubeDL.info
    playlist = {'_type': 'playlist', 'title': 'Public playlist', 'entries': [entry]}
    _fake_ytdlp(monkeypatch)
    CountingYoutubeDL.info = playlist

    info = youtube_service.get_info(PLAYLIST_URL)
    assert info['title'] == entry['title']
    assert info['qualities'][0]['label'] == '1080p'
    assert CountingYoutubeDL.calls[-1]['noplaylist'] is False
    assert CountingYoutubeDL.calls[-1]['playlistend'] == 1

    path = youtube_service.download(PLAYLIST_URL, title='Playlist first')
    assert os.path.isfile(path)
    assert CountingYoutubeDL.calls[-1]['noplaylist'] is False


def test_shorts_and_invalid_url_contract(monkeypatch):
    _fake_ytdlp(monkeypatch)
    assert youtube_service.get_info(SHORTS_URL)['type'] == 'YouTube Shorts'
    with pytest.raises(ValueError, match='playlist'):
        common.normalize_url('https://www.youtube.com/playlist?list=invalid!')
    with pytest.raises(ValueError, match='supported'):
        common.normalize_url('https://evil-youtube.com/watch?v=abc123')


def test_concurrent_downloads_respect_limit_and_are_isolated(monkeypatch, tmp_path):
    monkeypatch.setattr(common, 'DOWNLOAD_DIR', str(tmp_path))
    monkeypatch.setattr(youtube_service, 'ffmpeg_binary', lambda: None)
    monkeypatch.setenv('YOUTUBE_MAX_CONCURRENT_DOWNLOADS', '2')
    monkeypatch.setenv('YOUTUBE_REQUEST_DELAY', '0')

    active = {'now': 0, 'max': 0}
    lock = threading.Lock()

    def fake_download(instance, urls):
        with lock:
            active['now'] += 1
            active['max'] = max(active['max'], active['now'])
        try:
            time.sleep(0.02)
            original_download(instance, urls)
        finally:
            with lock:
                active['now'] -= 1

    _fake_ytdlp(monkeypatch)
    original_download = CountingYoutubeDL.download
    monkeypatch.setattr(CountingYoutubeDL, 'download', fake_download)

    with ThreadPoolExecutor(max_workers=6) as pool:
        paths = list(pool.map(
            lambda _index: youtube_service.download(YOUTUBE_URL, title='Concurrent'),
            range(6),
        ))

    assert len(paths) == 6
    assert len(set(paths)) == 6
    assert active['max'] <= 2
    assert all(os.path.isfile(path) for path in paths)


def test_api_download_passes_progress_and_cancel_hooks_via_context(client, monkeypatch):
    seen = {}

    def fake_download(_url, file_format='mp4', quality=None, title=None):
        progress_hook, cancel_event = youtube_service._request_hooks()
        seen['progress_hook'] = progress_hook
        seen['cancel_event'] = cancel_event
        seen['cancelled_during_work'] = cancel_event.is_set() if cancel_event else None
        progress_hook(50)
        path = os.path.join(common.DOWNLOAD_DIR, 'context-test.mp4')
        with open(path, 'wb') as handle:
            handle.write(b'media')
        return path

    monkeypatch.setattr(youtube_service, 'download', fake_download)

    response = client.post('/api/downloads', json={'url': YOUTUBE_URL, 'format': 'mp4'})

    assert response.status_code == 200
    assert callable(seen['progress_hook'])
    assert seen['cancel_event'] is not None
    assert seen['cancelled_during_work'] is False
    assert seen['cancel_event'].is_set()


def test_api_classifies_youtube_429_bot_and_invalid_url(client, monkeypatch):
    monkeypatch.setattr(
        youtube_service,
        '_extract',
        lambda _url, **_kwargs: (_ for _ in ()).throw(
            youtube_service._classify_error('ERROR: HTTP Error 429: Too Many Requests')
        ),
    )
    rate = client.get('/api/videos/info', params={'url': YOUTUBE_URL})
    assert rate.status_code == 503
    assert 'rate-limiting' in rate.json()['detail']

    monkeypatch.setattr(
        youtube_service,
        '_extract',
        lambda _url, **_kwargs: (_ for _ in ()).throw(
            youtube_service._classify_error("ERROR: Sign in to confirm you're not a bot")
        ),
    )
    bot = client.post('/api/downloads', json={'url': YOUTUBE_URL, 'format': 'mp4'})
    assert bot.status_code == 503
    assert bot.json()['detail'] == (
        'YouTube temporarily restricted downloads from this server (bot verification). Please try again later.'
    )

    invalid = client.get('/api/videos/info', params={'url': 'https://youtube.com/'})
    assert invalid.status_code == 400


def test_youtube_embed_mode_uses_data_api_and_returns_503_for_download(client, monkeypatch):
    import json
    from urllib.error import HTTPError

    monkeypatch.setenv('YOUTUBE_MODE', 'embed')
    monkeypatch.setenv('YOUTUBE_API_KEY', 'super-secret-api-key')

    api_payload = {
        'items': [{
            'id': 'jNQXAC9IVRw',
            'snippet': {
                'title': 'Me at the zoo',
                'channelTitle': 'jawed',
                'publishedAt': '2005-04-23T00:00:00Z',
                'thumbnails': {'high': {'url': 'https://i.ytimg.com/vi/jNQXAC9IVRw/hqdefault.jpg'}},
            },
            'contentDetails': {'duration': 'PT19S'},
            'statistics': {'viewCount': '300000000'},
        }],
    }

    class FakeResponse:
        status = 200

        def read(self):
            return json.dumps(api_payload).encode('utf-8')

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

    monkeypatch.setattr(youtube_service, 'urlopen', lambda _req, timeout=12: FakeResponse())

    info = client.get('/api/videos/info', params={'url': YOUTUBE_URL})
    assert info.status_code == 200
    body = info.json()
    assert body['title'] == 'Me at the zoo'
    assert body['embedUrl'] == 'https://www.youtube.com/embed/jNQXAC9IVRw'
    assert body['watchUrl'] == 'https://www.youtube.com/watch?v=jNQXAC9IVRw'
    assert body['formats'] == []
    assert body['availabilityMode'] == 'embed'
    assert 'not downloadable files' in body['availabilityNotice']
    assert 'super-secret-api-key' not in info.text

    dl = client.post('/api/downloads', json={'url': YOUTUBE_URL, 'format': 'mp4'})
    assert dl.status_code == 503
    assert "aren't available on this server" in dl.json()['detail']
    assert 'super-secret-api-key' not in dl.text

    # Upstream Data API 403 / timeout return 503 without leaking key
    def raise_http_error(_req, timeout=12):
        raise HTTPError(
            'https://www.googleapis.com/youtube/v3/videos?key=super-secret-api-key',
            403,
            'Forbidden',
            {},
            None,
        )

    monkeypatch.setattr(youtube_service, 'urlopen', raise_http_error)
    forbidden = client.get('/api/videos/info', params={'url': YOUTUBE_URL})
    assert forbidden.status_code == 503
    assert 'super-secret-api-key' not in forbidden.text

    monkeypatch.setattr(
        youtube_service,
        'urlopen',
        lambda _req, timeout=12: (_ for _ in ()).throw(TimeoutError('timed out')),
    )
    timed_out = client.get('/api/videos/info', params={'url': YOUTUBE_URL})
    assert timed_out.status_code == 503
    assert 'timed out' in timed_out.json()['detail'].lower()


def test_youtube_embed_mode_without_api_key_returns_503(client, monkeypatch):
    monkeypatch.setenv('YOUTUBE_MODE', 'embed')
    monkeypatch.delenv('YOUTUBE_API_KEY', raising=False)

    info = client.get('/api/videos/info', params={'url': YOUTUBE_URL})
    assert info.status_code == 503
    assert 'temporarily unavailable' in info.json()['detail'].lower()
    assert 'YOUTUBE_API_KEY' not in info.json()['detail']


def test_extract_video_id_supports_live_and_shorts_urls():
    assert youtube_service._extract_video_id('https://www.youtube.com/live/jNQXAC9IVRw') == 'jNQXAC9IVRw'
    assert youtube_service._extract_video_id('https://www.youtube.com/shorts/J9OD_v3tduY') == 'J9OD_v3tduY'
    assert youtube_service._extract_video_id('https://youtu.be/_LmQuAEe4OQ') == '_LmQuAEe4OQ'


def test_youtube_ytdlp_mode_falls_back_to_embed_on_bot_verification(client, monkeypatch):
    monkeypatch.setenv('YOUTUBE_MODE', 'ytdlp')
    monkeypatch.setenv('YOUTUBE_API_KEY', 'test-api-key')
    monkeypatch.setattr(
        youtube_service,
        '_extract',
        lambda _url, **_kwargs: (_ for _ in ()).throw(
            youtube_service._classify_error("ERROR: Sign in to confirm you're not a bot")
        ),
    )
    monkeypatch.setattr(
        youtube_service,
        'get_info_via_api',
        lambda url, fallback_reason=None: {
            'id': 'jNQXAC9IVRw',
            'platform': 'youtube',
            'title': 'Fallback title',
            'embedUrl': 'https://www.youtube.com/embed/jNQXAC9IVRw',
            'watchUrl': 'https://www.youtube.com/watch?v=jNQXAC9IVRw',
            'formats': [],
            'availabilityMode': 'embed',
            'availabilityNotice': fallback_reason,
        },
    )

    response = client.get('/api/videos/info', params={'url': YOUTUBE_URL})
    assert response.status_code == 200
    body = response.json()
    assert body['embedUrl'] == 'https://www.youtube.com/embed/jNQXAC9IVRw'
    assert 'bot verification' in body['availabilityNotice'].lower()


def test_platforms_status_and_health_include_availability(client, monkeypatch):
    monkeypatch.setenv('YOUTUBE_MODE', 'embed')
    monkeypatch.setenv('YOUTUBE_API_KEY', 'secret-key-not-exposed')

    status = client.get('/api/platforms/status')
    assert status.status_code == 200
    platforms = status.json()['platforms']
    assert platforms['youtube']['mode'] == 'embed'
    assert platforms['youtube']['status'] == 'metadata_only'
    assert platforms['youtube']['downloadAvailable'] is False
    assert platforms['instagram']['status'] == 'available'
    assert 'secret-key-not-exposed' not in status.text

    health = client.get('/api/health')
    assert health.status_code == 200
    assert 'platforms' in health.json()
    assert health.json()['platforms']['youtube']['downloadAvailable'] is False


def test_safe_log_text_redacts_google_api_key_query_param():
    raw = 'GET https://www.googleapis.com/youtube/v3/videos?id=abc&key=AIzaSySECRETKEY123'
    safe = youtube_service._safe_log_text(raw)
    assert 'AIzaSySECRETKEY123' not in safe
    assert 'key=***' in safe


def test_safe_log_text_redacts_credentials_cookies_tokens_and_paths():
    raw = (
        'proxy=http://alice:secretpass@proxy.example:8080 '
        'Cookie: session=supersecret123\n'
        'Authorization: Bearer mytoken456\n'
        'po_token=AbC._%12345 '
        'file=C:\\Users\\simha\\cookies\\youtube.txt '
        '/app/cookies/youtube.txt'
    )
    safe = youtube_service._safe_log_text(raw)

    assert 'secretpass' not in safe
    assert 'supersecret123' not in safe
    assert 'mytoken456' not in safe
    assert 'AbC._%12345' not in safe
    assert 'C:\\Users\\simha' not in safe
    assert '/app/cookies' not in safe
    assert '***@' in safe
    assert 'Cookie=***' in safe
    assert 'po_token=***' in safe
    assert '<redacted-path>' in safe
    assert '\n' not in safe


def test_diagnostic_helpers_extract_status_extractor_and_reason():
    captured = 'ERROR: [youtube] abc: HTTP Error 403: Forbidden\nWARNING: [youtube] challenge'

    assert youtube_service._http_status_from('unknown', captured) == '403'
    assert youtube_service._extractor_from(captured) == 'youtube'
    assert youtube_service._extractor_from('plain error') == 'unknown'
    assert youtube_service._failure_reason('ERROR: HTTP Error 429', '429') == 'http_429'
    assert youtube_service._failure_reason(captured, '403', bot_attempts=1) == 'bot_verification_or_403'
    assert youtube_service._failure_reason(captured, '403', bot_attempts=2) == 'server_ip_blocked'
    assert youtube_service._failure_reason('ERROR: Requested format is not available') == 'unsupported_format'
    assert youtube_service._failure_reason(
        'ERROR: No video formats found!', js_runtime_available=False
    ) == 'missing_js_runtime'
    assert youtube_service._failure_reason('YouTube download cancelled by client') == 'cancelled'


def test_capturing_logger_keeps_most_recent_bounded_lines():
    capture = youtube_service._CapturingLogger(limit=5)
    for index in range(10):
        capture.error(f'ERROR: line {index}')

    assert len(capture.lines) == 5
    assert capture.lines[0][1] == 'ERROR: line 5'


def test_js_runtime_available_requires_supported_version(monkeypatch):
    monkeypatch.setenv('YOUTUBE_JS_RUNTIMES', 'node')
    youtube_service._JS_RUNTIME_CACHE.clear()
    monkeypatch.setattr(youtube_service.shutil, 'which', lambda _name: '/usr/bin/node')

    def fake_run(_cmd, **_kwargs):
        return SimpleNamespace(stdout='v20.19.2\n', stderr='')

    monkeypatch.setattr('subprocess.run', fake_run)
    assert youtube_service._js_runtime_available() is False

    monkeypatch.setattr('subprocess.run', lambda *_a, **_k: SimpleNamespace(stdout='v24.24.0\n', stderr=''))
    youtube_service._JS_RUNTIME_CACHE.clear()
    assert youtube_service._js_runtime_available() is True


def test_missing_js_runtime_classification_is_explicit():
    error = youtube_service._classify_error(
        'ERROR: [youtube] abc: No video formats found!', js_runtime_available=False
    )
    assert 'from this server' in error.public_message
    assert 'JavaScript runtime' in error.internal_message


def test_extract_failure_logs_safe_structured_diagnostics(caplog, monkeypatch):
    caplog.set_level('DEBUG', logger='downly')
    monkeypatch.setenv('YOUTUBE_RETRY_BACKOFF', '0')
    monkeypatch.setenv('YOUTUBE_REQUEST_DELAY', '0')
    secret = 'Cookie: session=topsecret999'
    failing = RuntimeError(
        "ERROR: [youtube] abc: Sign in to confirm you're not a bot "
        'http://user:pass@proxy.example:8080 ' + secret
    )
    _fake_ytdlp(monkeypatch, errors=[failing, failing, failing])

    with pytest.raises(ServiceError, match='bot verification'):
        youtube_service.get_info(YOUTUBE_URL)

    messages = '\n'.join(record.getMessage() for record in caplog.records)
    assert 'youtube_extract_attempt_failed' in messages
    assert 'youtube_extract_failed' in messages
    assert 'http_status=403' in messages or 'extractor=youtube' in messages
    assert 'reason=server_ip_blocked' in messages
    assert 'server_ip_blocked=True' in messages
    assert 'topsecret999' not in messages
    assert 'pass@proxy.example' not in messages
    assert 'Traceback' not in messages


def test_download_failure_logs_safe_structured_diagnostics(caplog, monkeypatch, tmp_path):
    caplog.set_level('DEBUG', logger='downly')
    monkeypatch.setattr(common, 'DOWNLOAD_DIR', str(tmp_path))
    monkeypatch.setattr(youtube_service, 'ffmpeg_binary', lambda: '/usr/bin/ffmpeg')
    monkeypatch.setenv('YOUTUBE_REQUEST_DELAY', '0')
    _fake_ytdlp(monkeypatch)

    def failing_download(_instance, _urls):
        raise RuntimeError('ERROR: [youtube] abc: HTTP Error 429: Too Many Requests token=secretvalue42')

    monkeypatch.setattr(CountingYoutubeDL, 'download', failing_download)

    with pytest.raises(ServiceError, match='rate-limiting'):
        youtube_service.download(YOUTUBE_URL, title='Sample')

    messages = '\n'.join(record.getMessage() for record in caplog.records)
    assert 'youtube_download_failed' in messages
    assert 'http_status=429' in messages
    assert 'extractor=youtube' in messages
    assert 'reason=http_429' in messages
    assert 'secretvalue42' not in messages
    assert 'Traceback' not in messages
    assert list(tmp_path.iterdir()) == []


@pytest.mark.live
@pytest.mark.skipif(os.getenv('RUN_LIVE_YOUTUBE_TESTS') != '1', reason='requires live YouTube access')
def test_live_public_youtube_video_shorts_audio_and_qualities(tmp_path, monkeypatch):
    """Real extraction/download check; never guaranteed on restricted server IPs."""
    monkeypatch.setattr(common, 'DOWNLOAD_DIR', str(tmp_path))
    monkeypatch.setenv('YOUTUBE_REQUEST_DELAY', '1.0')
    monkeypatch.setenv('YOUTUBE_RETRY_BACKOFF', '2.0')

    info = youtube_service.get_info(YOUTUBE_URL)
    assert info['title'] == 'Me at the zoo'
    assert info['qualities']
    assert info['audioBitrates']

    short = youtube_service.get_info(SHORTS_URL)
    assert short['type'] == 'YouTube Shorts'
    assert short['durationSeconds'] <= 60

    quality = info['qualities'][0]['label']
    video = youtube_service.download(YOUTUBE_URL, 'mp4', quality, 'Me at the zoo')
    assert os.path.getsize(video) > 0

    audio = youtube_service.download(YOUTUBE_URL, 'mp3', '128 kbps', 'Me at the zoo')
    assert os.path.getsize(audio) > 0

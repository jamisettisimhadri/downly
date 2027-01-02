"""End-to-end feature coverage with mocked platform extraction.

All tests are offline: Instagram and yt-dlp calls are replaced with deterministic
fakes so CI does not depend on live platform access.
"""

import os
import shutil
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from types import SimpleNamespace

import pytest
from instaloader import exceptions as instagram_errors

from errors import ServiceError
from services import cleanup, common, instagram_service, youtube_service

REEL_URL = 'https://www.instagram.com/reel/REEL123/'
IMAGE_URL = 'https://www.instagram.com/p/PHOTO123/'
CAROUSEL_URL = 'https://www.instagram.com/p/CAROUSEL1/'
SHORTS_URL = 'https://www.youtube.com/shorts/Sh0rt12345'
YOUTUBE_URL = 'https://www.youtube.com/watch?v=dQw4w9WgXcQ'


class FakeSidecarNode:
    def __init__(self, is_video, display_url):
        self.is_video = is_video
        self.display_url = display_url


class FakePost:
    def __init__(self, *, typename='GraphImage', is_video=False, shortcode='ABC123',
                 caption='A caption', nodes=None):
        self.typename = typename
        self.is_video = is_video
        self.shortcode = shortcode
        self.caption = caption
        self.owner_username = 'creator'
        self.date = datetime(2026, 1, 15)
        self.video_duration = 17.5
        self.video_view_count = 12500
        self.url = 'https://example.com/photo.jpg'
        self._nodes = nodes or []

    def get_sidecar_nodes(self):
        return iter(self._nodes)


class FakeInstaloader:
    """Writes files matching the names Instaloader produces for each slide."""

    def __init__(self, post):
        self.post = post
        self.context = SimpleNamespace(is_logged_in=False)

    def download_post(self, _post, target):
        nodes = self.post._nodes or [FakeSidecarNode(self.post.is_video, self.post.url)]
        for index, node in enumerate(nodes, start=1):
            ext = 'mp4' if node.is_video else 'jpg'
            with open(f'{target}_{index}.{ext}', 'wb') as handle:
                handle.write(b'data' * (index + 1))


def _install_instagram(monkeypatch, post):
    loader = FakeInstaloader(post)
    monkeypatch.setattr(instagram_service, '_post', lambda _url: post)
    monkeypatch.setattr(instagram_service, '_loader', lambda: loader)
    monkeypatch.setattr(cleanup, 'cleanup_old_downloads', lambda: {'removed': 0})


def _youtube_info(**overrides):
    base = {
        'id': 'Sh0rt12345',
        'title': 'A quick recipe',
        'channel': 'Kitchen',
        'duration': 35,
        'view_count': 4200,
        'upload_date': '20260110',
        'thumbnail': 'https://example.com/thumb.jpg',
        'width': 1080,
        'height': 1920,
        'formats': [
            {'height': 1080, 'vcodec': 'avc1', 'width': 1080},
            {'height': 720, 'vcodec': 'avc1', 'width': 720},
            {'vcodec': 'none', 'abr': 192.0},
            {'vcodec': 'none', 'abr': 128.0},
        ],
    }
    base.update(overrides)
    return base


class FakeYoutubeDL:
    """Minimal yt-dlp-compatible object for extract_info and download."""

    instances = []

    def __init__(self, options):
        self.options = options
        FakeYoutubeDL.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def extract_info(self, url, download=False):
        assert download is False
        return FakeYoutubeDL.info

    def download(self, urls):
        assert urls
        outtmpl = self.options['outtmpl']
        ext = 'mp3' if self.options.get('postprocessors') else 'mp4'
        target = outtmpl.replace('%(id)s', FakeYoutubeDL.info['id']).replace('%(ext)s', ext)
        with open(target, 'wb') as handle:
            handle.write(b'fake-media-content')


def _install_youtube(monkeypatch, info=None, download_error=None):
    FakeYoutubeDL.instances.clear()
    FakeYoutubeDL.info = info or _youtube_info()
    FakeYoutubeDL.download_error = download_error
    original_download = FakeYoutubeDL.download

    def download(self, urls):
        if self.options.get('outtmpl') and FakeYoutubeDL.download_error:
            raise FakeYoutubeDL.download_error
        return original_download(self, urls)

    monkeypatch.setattr(FakeYoutubeDL, 'download', download)
    monkeypatch.setattr(youtube_service.yt_dlp, 'YoutubeDL', FakeYoutubeDL)
    monkeypatch.setattr(cleanup, 'cleanup_old_downloads', lambda: {'removed': 0})


# 1. Instagram Reel URL
def test_instagram_reel_info_and_mp4_download(client, monkeypatch):
    post = FakePost(typename='GraphVideo', is_video=True)
    _install_instagram(monkeypatch, post)

    info = client.get('/api/videos/info', params={'url': REEL_URL})
    assert info.status_code == 200
    body = info.json()
    assert body['type'] == 'Instagram Reel'
    assert body['formats'] == ['mp4', 'mp3']
    assert body['duration'] == '0:17'
    assert body['views'] == '12.5K views'
    assert body['isCarousel'] is False
    assert body['mediaItems'][0]['formats'] == ['mp4', 'mp3']

    created = client.post('/api/downloads', json={'url': REEL_URL, 'format': 'mp4'})
    assert created.status_code == 200
    assert created.json()['format'] == 'mp4'
    assert client.get(created.json()['downloadUrl']).status_code == 200


# 2. Instagram image URL
def test_instagram_single_image_has_jpg_only_and_downloads_jpg(client, monkeypatch):
    _install_instagram(monkeypatch, FakePost(typename='GraphImage'))

    info = client.get('/api/videos/info', params={'url': IMAGE_URL})
    assert info.status_code == 200
    body = info.json()
    assert body['formats'] == ['jpg']
    assert body['qualities'] == []
    assert body['audioBitrates'] == []
    assert body['mediaItems'][0]['formats'] == ['jpg']

    created = client.post('/api/downloads', json={'url': IMAGE_URL, 'format': 'jpg'})
    assert created.status_code == 200
    assert created.json()['format'] == 'jpg'
    stream = client.get(created.json()['downloadUrl'])
    assert stream.status_code == 200
    assert stream.headers['content-type'] == 'image/jpeg'

    # Never generate an MP4 option or allow an MP4 download for images.
    rejected = client.post('/api/downloads', json={'url': IMAGE_URL, 'format': 'mp4'})
    assert rejected.status_code == 502
    assert 'does not contain a video' in rejected.json()['detail'].lower()


# 3. Instagram carousel URL (multiple images and videos, per-item download)
def test_instagram_carousel_lists_every_item_and_downloads_selected_item(client, monkeypatch):
    nodes = [
        FakeSidecarNode(False, 'https://example.com/1.jpg'),
        FakeSidecarNode(False, 'https://example.com/2.jpg'),
        FakeSidecarNode(True, 'https://example.com/3.jpg'),
    ]
    post = FakePost(typename='GraphSidecar', nodes=nodes)
    _install_instagram(monkeypatch, post)

    info = client.get('/api/videos/info', params={'url': CAROUSEL_URL}).json()
    assert info['isCarousel'] is True
    assert info['formats'] == ['jpg', 'mp4', 'mp3']
    assert [item['kind'] for item in info['mediaItems']] == ['image', 'image', 'video']
    assert [item['formats'] for item in info['mediaItems']] == [
        ['jpg'], ['jpg'], ['mp4', 'mp3'],
    ]

    second_image = client.post(
        '/api/downloads',
        json={'url': CAROUSEL_URL, 'format': 'jpg', 'mediaIndex': 1},
    )
    assert second_image.status_code == 200
    assert ' 2.jpg' in second_image.json()['fileName']

    video_slide = client.post(
        '/api/downloads',
        json={'url': CAROUSEL_URL, 'format': 'mp4', 'mediaIndex': 2},
    )
    assert video_slide.status_code == 200
    assert ' 3.mp4' in video_slide.json()['fileName']

    bad_pairing = client.post(
        '/api/downloads',
        json={'url': CAROUSEL_URL, 'format': 'mp4', 'mediaIndex': 0},
    )
    assert bad_pairing.status_code == 502
    assert 'cannot be downloaded as MP4' in bad_pairing.json()['detail']


# 4. YouTube Shorts URL (and youtu.be metadata detection)
@pytest.mark.parametrize('url', [SHORTS_URL, YOUTUBE_URL, 'https://youtu.be/Sh0rt12345'])
def test_youtube_shorts_and_regular_video_info(client, monkeypatch, url):
    _install_youtube(monkeypatch, _youtube_info())

    response = client.get('/api/videos/info', params={'url': url})
    assert response.status_code == 200
    body = response.json()
    assert body['type'] == 'YouTube Shorts'
    assert body['title'] == 'A quick recipe'
    assert body['duration'] == '0:35'
    assert body['thumbnail'] == 'https://example.com/thumb.jpg'
    assert [option['label'] for option in body['qualities']] == ['1080p', '720p']
    assert [option['label'] for option in body['audioBitrates']] == ['192 kbps', '128 kbps']


# 5. Regular YouTube URL keeps working with MP4/MP3 downloads
def test_regular_youtube_download_mp4_and_mp3(client, monkeypatch):
    info = _youtube_info(id='dQw4w9WgXcQ', title='Long video', duration=504, width=1920, height=1080)
    _install_youtube(monkeypatch, info)
    monkeypatch.setattr(youtube_service, 'ffmpeg_binary', lambda: '/usr/bin/ffmpeg')
    monkeypatch.setattr(youtube_service, 'require_ffmpeg', lambda: '/usr/bin/ffmpeg')

    mp4 = client.post('/api/downloads', json={'url': YOUTUBE_URL, 'format': 'mp4', 'quality': '720p'})
    assert mp4.status_code == 200
    assert client.get(mp4.json()['downloadUrl']).status_code == 200

    mp3 = client.post('/api/downloads', json={'url': YOUTUBE_URL, 'format': 'mp3', 'quality': '192 kbps'})
    assert mp3.status_code == 200
    assert any(
        instance.options.get('postprocessors') for instance in FakeYoutubeDL.instances
    )

    assert client.get('/api/videos/info', params={'url': YOUTUBE_URL}).json()['type'] == 'YouTube Video'


# 6. Invalid URLs
@pytest.mark.parametrize('url', [
    'https://evil-youtube.com/watch?v=abc123',
    'https://youtube.com@evil.example/watch?v=abc123',
    'ftp://youtube.com/watch?v=abc123',
    'https://youtube.com/',
    'https://www.instagram.com/profile/',
])
def test_invalid_urls_return_400_without_extraction(client, monkeypatch, url):
    called = []
    monkeypatch.setattr(instagram_service, '_post', lambda _url: called.append('ig'))
    monkeypatch.setattr(youtube_service, '_extract', lambda _url: called.append('yt'))

    response = client.get('/api/videos/info', params={'url': url})
    assert response.status_code == 400
    assert called == []


# 7. Unsupported media / unsupported format
def test_unsupported_media_and_format_errors(client, monkeypatch):
    post = FakePost(typename='GraphImage')
    _install_instagram(monkeypatch, post)

    rejected = client.post('/api/downloads', json={'url': IMAGE_URL, 'format': 'webm'})
    assert rejected.status_code == 400

    unavailable = client.get('/api/videos/info', params={'url': IMAGE_URL})
    monkeypatch.setattr(instagram_service, '_media_nodes', lambda _post: [])
    empty = client.get('/api/videos/info', params={'url': IMAGE_URL})
    assert unavailable.status_code == 200
    assert empty.status_code == 502
    assert 'no downloadable media' in empty.json()['detail'].lower()


# 8. Extraction failures (403, 429, sign-in, bot, timeout, private)
@pytest.mark.parametrize(('detail', 'expected', 'status_code'), [
    ('ERROR: HTTP Error 403: Forbidden', 'temporarily restricted', 503),
    ('ERROR: HTTP Error 429: Too Many Requests', 'rate-limiting', 503),
    ('ERROR: Sign in to confirm you\'re not a bot', 'temporarily restricted', 503),
    ('ERROR: Sign in to verify your age', 'authentication', 502),
    ('ERROR: connection timed out', 'Network connection failed.', 503),
    ('ERROR: Video unavailable', 'This video is unavailable.', 502),
    ('ERROR: requested format is not available', 'format', 502),
])
def test_youtube_extraction_failures_are_classified(client, monkeypatch, detail, expected, status_code):
    monkeypatch.setattr(
        youtube_service,
        '_extract',
        lambda _url: (_ for _ in ()).throw(youtube_service._classify_error(detail)),
    )

    response = client.get('/api/videos/info', params={'url': YOUTUBE_URL})
    assert response.status_code == status_code
    assert expected.lower() in response.json()['detail'].lower()


@pytest.mark.parametrize(('exc', 'expected'), [
    (instagram_errors.QueryReturnedForbiddenException('403 Forbidden'), 'private or restricted'),
    (instagram_errors.TooManyRequestsException('429'), 'rate-limiting'),
    (instagram_errors.QueryReturnedNotFoundException('404'), 'unavailable'),
    (TimeoutError('timed out'), 'did not respond in time'),
])
def test_instagram_extraction_failures_are_classified(client, monkeypatch, exc, expected):
    def fail(_url):
        raise instagram_service._classify_error(exc)

    monkeypatch.setattr(instagram_service, '_post', fail)

    response = client.get('/api/videos/info', params={'url': IMAGE_URL})
    assert response.status_code == 502
    assert expected.lower() in response.json()['detail'].lower()


# 9. Image-only post handling (no invalid MP4 options)
def test_image_only_post_never_offers_video_or_audio(client, monkeypatch):
    _install_instagram(monkeypatch, FakePost(typename='GraphImage'))
    body = client.get('/api/videos/info', params={'url': IMAGE_URL}).json()
    assert body['formats'] == ['jpg']
    assert body['qualities'] == []
    assert body['audioBitrates'] == []
    assert all(item['formats'] == ['jpg'] for item in body['mediaItems'])


# 10. Concurrent extraction requests
def test_concurrent_extraction_requests_are_isolated(client, monkeypatch):
    _install_youtube(monkeypatch, _youtube_info())

    def lookup(index):
        return client.get('/api/videos/info', params={'url': YOUTUBE_URL, 'n': index}).status_code

    with ThreadPoolExecutor(max_workers=6) as pool:
        statuses = list(pool.map(lookup, range(12)))

    assert statuses == [200] * 12


# 11. Stale preview prevention (backend returns sourceUrl for the exact request)
def test_info_response_includes_requested_source_url(client, monkeypatch):
    _install_youtube(monkeypatch, _youtube_info(id='secondvideo', title='Second'))

    first = client.get('/api/videos/info', params={'url': YOUTUBE_URL}).json()
    second = client.get(
        '/api/videos/info',
        params={'url': 'https://www.youtube.com/watch?v=secondvideo'},
    ).json()

    assert first['sourceUrl'] == YOUTUBE_URL
    assert second['sourceUrl'] == 'https://www.youtube.com/watch?v=secondvideo'
    assert second['title'] == 'Second'


# 12. Temporary file cleanup on failure and token errors
def test_failed_download_removes_temporary_job_folder(client, monkeypatch):
    _install_instagram(monkeypatch, FakePost(typename='GraphVideo', is_video=True))
    monkeypatch.setattr(
        instagram_service,
        '_loader',
        lambda: SimpleNamespace(download_post=lambda *_args, **_kwargs: (_ for _ in ()).throw(
            instagram_errors.QueryReturnedNotFoundException('404')
        )),
    )

    before = set(os.listdir(common.DOWNLOAD_DIR))
    response = client.post('/api/downloads', json={'url': REEL_URL, 'format': 'mp4'})
    after = set(os.listdir(common.DOWNLOAD_DIR))

    assert response.status_code == 502
    assert after == before


def test_youtube_download_failure_removes_temporary_job_folder(client, monkeypatch):
    _install_youtube(monkeypatch, download_error=RuntimeError('requested format is not available'))
    monkeypatch.setattr(youtube_service, 'ffmpeg_binary', lambda: None)

    before = set(os.listdir(common.DOWNLOAD_DIR))
    response = client.post('/api/downloads', json={'url': YOUTUBE_URL, 'format': 'mp4'})
    after = set(os.listdir(common.DOWNLOAD_DIR))

    assert response.status_code == 502
    assert 'format' in response.json()['detail'].lower()
    assert after == before


def test_token_failure_removes_temporary_download(client, monkeypatch):
    _install_instagram(monkeypatch, FakePost(typename='GraphImage'))

    created_paths = []
    real_create = __import__('download_tokens').create

    def failing_create(*args, **kwargs):
        created_paths.append(args[0])
        raise ServiceError('Token store unavailable.')

    monkeypatch.setattr(__import__('download_tokens'), 'create', failing_create)
    result = client.post('/api/downloads', json={'url': IMAGE_URL, 'format': 'jpg'})
    assert result.status_code == 502
    assert created_paths and not os.path.exists(created_paths[0])
    assert real_create  # keep import referenced

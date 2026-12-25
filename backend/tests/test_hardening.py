import os
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

import download_tokens
from errors import ServiceError
from rate_limit import RateLimiter
from services import cleanup, common, instagram_service, youtube_service


class FakeAuth:
    def __init__(self, host='testclient'):
        self.host = host


class FakeRequest:
    def __init__(self, headers=None, host='testclient'):
        self.headers = headers or {}
        self.client = FakeAuth(host)


@pytest.mark.parametrize(
    ('abr', 'expected'),
    [
        (128, '128 kbps'),
        (128.0, '128 kbps'),
        ('128.0', '128 kbps'),
        ('192', '192 kbps'),
        (320.5, '320 kbps'),
        (None, None),
        ('', None),
        ('unknown', None),
        (0, None),
    ],
)
def test_youtube_audio_bitrate_parsing_handles_numeric_and_invalid_values(monkeypatch, abr, expected):
    info = {
        'id': 'vid',
        'title': 'Title',
        'formats': [
            {'height': 360, 'vcodec': 'h264'},
            {'height': 360, 'vcodec': 'h264'},
            {'abr': abr, 'vcodec': 'none'},
            {'abr': 128.0, 'vcodec': 'none'},
            {'abr': 128, 'vcodec': 'none'},
        ],
    }
    monkeypatch.setattr(youtube_service, '_extract', lambda _url: (info, {}))

    result = youtube_service.get_info('https://www.youtube.com/watch?v=vid')

    labels = [item['label'] for item in result['audioBitrates']]
    if expected:
        assert expected in labels
    assert len(labels) == len(set(labels))
    assert labels == sorted(labels, reverse=True)
    assert [item['label'] for item in result['qualities']] == ['360p']


def test_youtube_bitrate_helper_normalizes_values():
    assert youtube_service._bitrate_from('192 kbps') == '192'
    assert youtube_service._bitrate_from('128.0') == '128'
    assert youtube_service._bitrate_from(None) == '192'
    assert youtube_service._bitrate_from('garbage') == '192'


@pytest.mark.parametrize(
    ('detail', 'expected'),
    [
        ('ERROR: [youtube] abc: This video is unavailable', 'This video is unavailable.'),
        ('ERROR: [youtube] abc: Private video', 'This video requires authentication.'),
        ('ERROR: [youtube] abc: This video is DRM protected', 'DRM-protected'),
        ('ERROR: [youtube] abc: Sign in to confirm you\'re not a bot',
         'YouTube temporarily restricted downloads from this server (bot verification or server IP block). Please try again later.'),
        ('ERROR: [youtube] abc: Video unavailable. This video is unavailable', 'This video is unavailable.'),
    ],
)
def test_youtube_error_classification_gives_accurate_public_message(detail, expected):
    service_error = youtube_service._classify_error(detail)
    assert expected.lower() in service_error.public_message.lower()
    assert detail not in service_error.public_message


def test_youtube_error_classification_fails_fast_for_unavailable(monkeypatch):
    calls = []

    def failing_extract(*_args, **_kwargs):
        calls.append(True)
        raise RuntimeError('ERROR: [youtube] abc: This video is unavailable')

    monkeypatch.setattr(youtube_service.yt_dlp, 'YoutubeDL', failing_extract)

    with pytest.raises(ServiceError, match='unavailable'):
        youtube_service.get_info('https://www.youtube.com/watch?v=abc')

    assert len(calls) == 1


def test_youtube_cookies_are_explicit_only_and_proxy_is_supported(monkeypatch, tmp_path):
    monkeypatch.delenv('YOUTUBE_COOKIES_FILE', raising=False)
    monkeypatch.setenv('YOUTUBE_PROXY', 'http://proxy.example:8080')
    cookie_dir = tmp_path / 'cookies'
    cookie_dir.mkdir()
    cookie_file = cookie_dir / 'youtube.txt'
    cookie_file.write_text('# Netscape HTTP Cookie File\n')
    backend_dir = tmp_path / 'backend'
    backend_dir.mkdir()
    monkeypatch.setattr(youtube_service, '__file__', str(backend_dir / 'services' / 'youtube_service.py'))

    # A cookies/youtube.txt file is NOT auto-detected.
    options = youtube_service._base_options(['web_embedded'])
    assert 'cookiefile' not in options
    assert 'cookiesfrombrowser' not in options
    assert options['proxy'] == 'http://proxy.example:8080'
    assert options['extractor_args']['youtube']['player_client'] == ['web_embedded']

    # Only an explicitly configured file is used.
    monkeypatch.setenv('YOUTUBE_COOKIES_FILE', str(cookie_file))
    options = youtube_service._base_options(['web_embedded'])
    assert options['cookiefile'] == str(cookie_file)
    assert 'cookiesfrombrowser' not in options


def test_instagram_image_only_post_has_image_format_only(monkeypatch):
    post = SimpleNamespace(
        is_video=False,
        typename='GraphImage',
        caption='Just a photo',
        owner_username='creator',
        shortcode='PHOTO1',
        date=None,
        video_duration=None,
        video_view_count=None,
        video_play_count=None,
    )
    monkeypatch.setattr(instagram_service, '_post', lambda _url: post)

    result = instagram_service.get_info('https://www.instagram.com/p/PHOTO1/')

    assert result['formats'] == ['jpg']
    assert result['qualities'] == []
    assert result['audioBitrates'] == []
    assert result['mediaItems'][0]['formats'] == ['jpg']
    assert result['isCarousel'] is False


def test_instagram_video_post_exposes_mp4_and_mp3(monkeypatch):
    post = SimpleNamespace(
        is_video=True,
        typename='GraphVideo',
        caption='A reel',
        owner_username='creator',
        shortcode='REEL1',
        date=None,
        video_duration=15,
        video_view_count=1000,
        video_play_count=None,
    )
    monkeypatch.setattr(instagram_service, '_post', lambda _url: post)

    result = instagram_service.get_info('https://www.instagram.com/reel/REEL1/')

    assert result['formats'] == ['mp4', 'mp3']
    assert result['qualities'] == [{'label': 'Original', 'size': '—', 'note': 'Source quality'}]
    assert result['audioBitrates'][0]['label'] == '320 kbps'


def test_instagram_carousel_with_video_exposes_formats(monkeypatch):
    post = SimpleNamespace(
        is_video=False,
        typename='GraphSidecar',
        caption='Carousel',
        owner_username='creator',
        shortcode='CAR1',
        date=None,
        video_duration=None,
        video_view_count=None,
        video_play_count=None,
        get_sidecar_nodes=lambda: [
            SimpleNamespace(is_video=False),
            SimpleNamespace(is_video=True),
        ],
    )
    monkeypatch.setattr(instagram_service, '_post', lambda _url: post)

    result = instagram_service.get_info('https://www.instagram.com/p/CAR1/')

    assert result['formats'] == ['jpg', 'mp4', 'mp3']
    assert result['isCarousel'] is True
    assert [item['formats'] for item in result['mediaItems']] == [['jpg'], ['mp4', 'mp3']]


def test_instagram_image_only_carousel_has_image_formats_only(monkeypatch):
    post = SimpleNamespace(
        is_video=False,
        typename='GraphSidecar',
        caption='Photo carousel',
        owner_username='creator',
        shortcode='CAR2',
        date=None,
        video_duration=None,
        video_view_count=None,
        video_play_count=None,
        get_sidecar_nodes=lambda: [SimpleNamespace(is_video=False), SimpleNamespace(is_video=False)],
    )
    monkeypatch.setattr(instagram_service, '_post', lambda _url: post)

    result = instagram_service.get_info('https://www.instagram.com/p/CAR2/')

    assert result['formats'] == ['jpg']
    assert [item['formats'] for item in result['mediaItems']] == [['jpg'], ['jpg']]


def test_instagram_download_rejects_image_only_post(monkeypatch):
    post = SimpleNamespace(is_video=False, typename='GraphImage')
    monkeypatch.setattr(instagram_service, '_post', lambda _url: post)

    with pytest.raises(ServiceError, match='does not contain a video'):
        instagram_service.download('https://www.instagram.com/p/PHOTO1/', file_format='mp4')


def test_instagram_mp3_uses_fixed_bitrate_flag(monkeypatch, tmp_path):
    folder = tmp_path / 'job'
    folder.mkdir()
    source = folder / 'source.mp4'
    source.write_bytes(b'video')
    commands = []

    post = SimpleNamespace(
        is_video=True,
        typename='GraphVideo',
        shortcode='REEL1',
        get_sidecar_nodes=None,
    )
    monkeypatch.setattr(instagram_service, '_post', lambda _url: post)
    monkeypatch.setattr(common, 'DOWNLOAD_DIR', str(tmp_path))
    monkeypatch.setattr(instagram_service, 'ensure_download_dir', lambda: str(tmp_path))
    monkeypatch.setattr(instagram_service, 'require_ffmpeg', lambda: 'ffmpeg')
    monkeypatch.setattr(instagram_service, 'find_downloaded_file', lambda _folder, _ext: str(source))

    def fake_loader():
        return SimpleNamespace(download_post=lambda _post, target: None)

    monkeypatch.setattr(instagram_service, '_loader', fake_loader)

    def fake_run(command, **_kwargs):
        commands.append(command)
        Path(command[-1]).write_bytes(b'mp3')
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(subprocess, 'run', fake_run)

    result = instagram_service.download(
        'https://www.instagram.com/reel/REEL1/',
        file_format='mp3',
        quality='320 kbps',
        title='My Reel',
    )

    assert commands[0][commands[0].index('-b:a') + 1] == '320k'
    assert '-q:a' not in commands[0]
    assert result.endswith('My Reel.mp3')


def test_ffmpeg_discovery_uses_env_or_path(monkeypatch, tmp_path):
    monkeypatch.delenv('FFMPEG_PATH', raising=False)
    monkeypatch.delenv('FFMPEG_BINARY', raising=False)

    path_dir = tmp_path / 'pathbin'
    path_dir.mkdir()
    path_ffmpeg = path_dir / ('ffmpeg.exe' if os.name == 'nt' else 'ffmpeg')
    path_ffmpeg.write_bytes(b'')
    if os.name != 'nt':
        path_ffmpeg.chmod(0o755)
    monkeypatch.setenv('PATH', str(path_dir))

    discovered = common.ffmpeg_binary()
    assert discovered is not None
    assert discovered.lower() == str(path_ffmpeg).lower()

    custom_dir = tmp_path / 'custom'
    custom_dir.mkdir()
    custom_ffmpeg = custom_dir / ('ffmpeg.exe' if os.name == 'nt' else 'ffmpeg')
    custom_ffmpeg.write_bytes(b'')
    monkeypatch.setenv('FFMPEG_PATH', str(custom_ffmpeg))
    assert common.ffmpeg_binary() == str(custom_ffmpeg)


def test_require_ffmpeg_raises_safe_error_when_missing(monkeypatch):
    monkeypatch.setattr(common, 'ffmpeg_binary', lambda: None)
    with pytest.raises(ServiceError, match='FFmpeg is not installed'):
        common.require_ffmpeg()


def test_rate_limiter_ignores_forwarded_headers_by_default():
    limiter = RateLimiter()
    limiter.trust_proxy_headers = False
    request = FakeRequest({'x-forwarded-for': '203.0.113.9'})

    assert limiter.client_ip(request) == 'testclient'


def test_rate_limiter_trusts_forwarded_headers_when_enabled():
    limiter = RateLimiter()
    limiter.trust_proxy_headers = True
    request = FakeRequest({'x-forwarded-for': '203.0.113.9, 10.0.0.1'})

    assert limiter.client_ip(request) == '203.0.113.9'


def test_cleanup_refuses_paths_outside_download_dir(tmp_path, monkeypatch):
    folder = tmp_path / 'downloads'
    folder.mkdir()
    outside = tmp_path / 'outside.txt'
    outside.write_bytes(b'secret')
    monkeypatch.setattr(common, 'DOWNLOAD_DIR', str(folder))

    assert cleanup._delete(str(outside)) is False
    assert outside.exists()


def test_cleanup_handles_locked_or_failing_delete(tmp_path, monkeypatch):
    folder = tmp_path / 'downloads'
    folder.mkdir()
    target = folder / 'locked.mp4'
    target.write_bytes(b'locked')
    monkeypatch.setattr(common, 'DOWNLOAD_DIR', str(folder))
    monkeypatch.setattr(cleanup.shutil, 'rmtree', lambda _path: (_ for _ in ()).throw(OSError('locked')))
    monkeypatch.setattr(cleanup.os, 'remove', lambda _path: (_ for _ in ()).throw(OSError('locked')))

    stats = cleanup.cleanup_old_downloads(ttl_hours=0, max_mb=0)

    assert stats['removed'] == 0
    assert target.exists()


def test_cleanup_background_worker_does_not_duplicate():
    stop_first = cleanup.start_background_cleanup(interval_seconds=3600)
    stop_second = cleanup.start_background_cleanup(interval_seconds=3600)
    try:
        assert stop_first == stop_second
    finally:
        stop_first()


def test_download_tokens_reject_outside_paths(tmp_path, monkeypatch):
    download_tokens.reset()
    monkeypatch.setattr(common, 'DOWNLOAD_DIR', str(tmp_path / 'downloads'))
    (tmp_path / 'downloads').mkdir()
    outside = tmp_path / 'secret.mp4'
    outside.write_bytes(b'secret')

    with pytest.raises(ValueError, match='outside'):
        download_tokens.create(str(outside), 'secret.mp4', 'video/mp4', 6)


def test_download_tokens_expire(tmp_path, monkeypatch):
    download_tokens.reset()
    folder = tmp_path / 'downloads'
    folder.mkdir()
    monkeypatch.setattr(common, 'DOWNLOAD_DIR', str(folder))
    media = folder / 'clip.mp4'
    media.write_bytes(b'clip')

    entry = download_tokens.create(str(media), 'clip.mp4', 'video/mp4', 4, ttl_seconds=30)
    assert download_tokens.get(entry['token']) is not None

    # Force expiration without waiting.
    with download_tokens._LOCK:
        download_tokens._TOKENS[entry['token']]['expiresAt'] = time.time() - 1

    assert download_tokens.get(entry['token']) is None
    download_tokens.reset()


def test_download_lifecycle_with_cleanup(tmp_path, monkeypatch):
    download_tokens.reset()
    folder = tmp_path / 'downloads'
    folder.mkdir()
    monkeypatch.setattr(common, 'DOWNLOAD_DIR', str(folder))

    job = folder / 'job'
    job.mkdir()
    media = job / 'video.mp4'
    media.write_bytes(b'v' * 512)
    entry = download_tokens.create(str(media), 'video.mp4', 'video/mp4', 512)

    cleanup.mark_active(str(media))
    stats_active = cleanup.cleanup_old_downloads(ttl_hours=0, max_mb=0)
    assert stats_active['removed'] == 0
    cleanup.unmark_active(str(media))

    stats = cleanup.cleanup_old_downloads(ttl_hours=0, max_mb=0)
    assert stats['removed'] == 1
    assert download_tokens.get(entry['token']) is None
    download_tokens.reset()

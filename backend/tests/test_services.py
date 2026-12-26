import os
import time

import pytest

from services import cleanup, common, instagram_service, youtube_service


@pytest.mark.parametrize(
    ('url', 'expected'),
    [
        ('youtu.be/abc123', 'https://youtu.be/abc123'),
        ('https://www.youtube.com/watch?v=abc', 'https://www.youtube.com/watch?v=abc'),
        ('instagram.com/reel/ABC/', 'https://instagram.com/reel/ABC/'),
    ],
)
def test_normalize_url_accepts_supported_hosts(url, expected):
    assert common.normalize_url(url) == expected


@pytest.mark.parametrize(
    ('url', 'message'),
    [
        ('https://user:pass@youtube.com/watch?v=abc', 'credentials'),
        ('https://youtube.com@evil.example/watch?v=abc', 'credentials'),
        ('https://evil-youtube.com/watch?v=abc', 'supported'),
        ('https://youtube.com.evil.example/watch?v=abc', 'supported'),
        ('ftp://youtube.com/watch?v=abc', 'http'),
        ('https://youtube.com:8080/watch?v=abc', 'port'),
        ('https://localhost/watch?v=abc', 'host'),
        ('https://youtube.com/a\\b', 'unsupported characters'),
    ],
)
def test_normalize_url_rejects_unsafe_urls(url, message):
    with pytest.raises(ValueError, match=message):
        common.normalize_url(url)


def test_detect_platform_uses_exact_host_allowlist():
    assert common.detect_platform('https://m.youtube.com/shorts/abc') == 'youtube'
    assert common.detect_platform('https://www.instagram.com/reel/ABC/') == 'instagram'
    with pytest.raises(ValueError):
        common.detect_platform('https://sub.instagram.com/reel/ABC/')


def test_safe_filename_strips_slashes_and_keeps_extension():
    assert common.safe_filename('A/B: Test?', 'mp4') == 'A B Test.mp4'
    assert common.safe_filename('', 'MP3') == 'downly-video.mp3'


def test_youtube_get_info_maps_formats(monkeypatch):
    info = {
        'id': 'abc123',
        'title': 'Sample video',
        'channel': 'Sample channel',
        'duration': 125,
        'view_count': 2400,
        'upload_date': '20250115',
        'thumbnail': 'https://example.com/thumb.jpg',
        'formats': [
            {'height': 360, 'vcodec': 'h264'},
            {'height': 1080, 'vcodec': 'h264'},
            {'abr': 192, 'vcodec': 'none'},
            {'abr': 128, 'vcodec': 'none'},
        ],
    }
    monkeypatch.setenv('YOUTUBE_API_KEY', 'test-key')
    class R:
        status=200
        def read(self): return '{}'
        def __enter__(self): return self
        def __exit__(self,*a): return False
    monkeypatch.setattr(youtube_service, 'urlopen', lambda request, timeout=10: R())

    result = youtube_service.get_info('https://www.youtube.com/shorts/abc123')

    assert result['id'] == 'abc123'
    assert result['type'] == 'YouTube Shorts'
    assert [item['label'] for item in result['qualities']] == ['1080p', '360p']
    assert [item['label'] for item in result['audioBitrates']] == ['192 kbps', '128 kbps']
    assert result['duration'] == '2:05'


def test_instagram_shortcode_from_rejects_path_traversal():
    assert instagram_service.shortcode_from(
        'https://www.instagram.com/reel/ABC123/?igsh=xyz'
    ) == 'ABC123'
    with pytest.raises(ValueError):
        instagram_service.shortcode_from('https://www.instagram.com/reel/../secret')


def test_cleanup_removes_expired_files_but_keeps_recent_ones(tmp_path, monkeypatch):
    folder = tmp_path / 'downloads'
    monkeypatch.setattr(common, 'DOWNLOAD_DIR', str(folder))
    folder.mkdir()

    old = folder / 'old-job'
    old.mkdir()
    (old / 'video.mp4').write_bytes(b'x' * 100)
    old_time = time.time() - 48 * 3600
    os.utime(old / 'video.mp4', (old_time, old_time))
    os.utime(old, (old_time, old_time))

    recent = folder / 'recent-job'
    recent.mkdir()
    (recent / 'video.mp4').write_bytes(b'y' * 100)

    stats = cleanup.cleanup_old_downloads(ttl_hours=24, max_mb=0)

    assert not old.exists()
    assert recent.exists()
    assert stats['removed'] == 1
    assert stats['freedBytes'] == 100


def test_cleanup_skips_files_being_streamed(tmp_path, monkeypatch):
    folder = tmp_path / 'downloads'
    monkeypatch.setattr(common, 'DOWNLOAD_DIR', str(folder))
    folder.mkdir()

    active = folder / 'active-job'
    active.mkdir()
    active_file = active / 'video.mp4'
    active_file.write_bytes(b'z' * 100)
    old_time = time.time() - 3600
    os.utime(active, (old_time, old_time))

    cleanup.mark_active(str(active_file))
    try:
        stats = cleanup.cleanup_old_downloads(ttl_hours=0.1, max_mb=0)
        assert active.exists()
        assert stats['removed'] == 0
    finally:
        cleanup.unmark_active(str(active_file))


def test_cleanup_enforces_size_cap(tmp_path, monkeypatch):
    folder = tmp_path / 'downloads'
    monkeypatch.setattr(common, 'DOWNLOAD_DIR', str(folder))
    folder.mkdir()

    for index in range(3):
        job = folder / f'job-{index}'
        job.mkdir()
        (job / 'video.mp4').write_bytes(b'x' * 1000)
        older = time.time() - 3600 + index * 60
        os.utime(job, (older, older))

    stats = cleanup.cleanup_old_downloads(ttl_hours=24, max_mb=0.002)

    assert stats['removed'] == 1
    assert stats['remainingBytes'] <= 0.002 * 1024 * 1024

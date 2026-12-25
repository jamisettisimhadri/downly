import os
import time

import pytest

import download_tokens
from errors import ServiceError
from rate_limit import RateLimiter
from services import cleanup, common


class FakeAuth:
    def __init__(self, host='testclient'):
        self.host = host


class FakeRequest:
    def __init__(self, headers=None, host='testclient'):
        self.headers = headers or {}
        self.client = FakeAuth(host)


def test_rate_limiter_blocks_after_limit(monkeypatch):
    from fastapi import HTTPException
    monkeypatch.setenv('RATE_LIMIT_WINDOW_SECONDS', '60')
    monkeypatch.setenv('RATE_LIMIT_INFO_PER_MINUTE', '2')
    monkeypatch.setenv('RATE_LIMIT_DOWNLOADS_PER_MINUTE', '5')
    monkeypatch.setenv('TRUST_PROXY_HEADERS', 'false')
    limiter = RateLimiter()
    request = FakeRequest()
    assert limiter.check(request, 'info', limiter.info_limit)['limited'] is False
    assert limiter.check(request, 'info', limiter.info_limit)['limited'] is False
    with pytest.raises(HTTPException) as exc:
        limiter.check(request, 'info', limiter.info_limit)
    assert exc.value.status_code == 429


def test_rate_limiter_ignores_spoofed_forwarded_for_by_default(monkeypatch):
    from fastapi import HTTPException
    monkeypatch.setenv('TRUST_PROXY_HEADERS', 'false')
    monkeypatch.setenv('RATE_LIMIT_WINDOW_SECONDS', '60')
    monkeypatch.setenv('RATE_LIMIT_INFO_PER_MINUTE', '1')
    limiter = RateLimiter()
    first = FakeRequest(headers={'x-forwarded-for': '203.0.113.10'}, host='10.0.0.5')
    second = FakeRequest(headers={'x-forwarded-for': '203.0.113.99'}, host='10.0.0.5')
    assert limiter.check(first, 'info', limiter.info_limit)['limited'] is False
    with pytest.raises(HTTPException) as exc:
        limiter.check(second, 'info', limiter.info_limit)
    assert exc.value.status_code == 429


def test_rate_limiter_uses_forwarded_for_only_when_trusted(monkeypatch):
    monkeypatch.setenv('TRUST_PROXY_HEADERS', 'true')
    monkeypatch.setenv('RATE_LIMIT_WINDOW_SECONDS', '60')
    monkeypatch.setenv('RATE_LIMIT_INFO_PER_MINUTE', '1')
    limiter = RateLimiter()
    first = FakeRequest(headers={'x-forwarded-for': '203.0.113.10'}, host='10.0.0.5')
    second = FakeRequest(headers={'x-forwarded-for': '203.0.113.99'}, host='10.0.0.5')
    assert limiter.check(first, 'info', limiter.info_limit)['limited'] is False
    assert limiter.check(second, 'info', limiter.info_limit)['limited'] is False


def test_download_token_expires(monkeypatch):
    monkeypatch.setenv('DOWNLOAD_TOKEN_TTL_SECONDS', '30')
    path = os.path.join(common.ensure_download_dir(), 'token-test.txt')
    with open(path, 'wb') as handle:
        handle.write(b'hello')

    token = download_tokens.create(path, 'token-test.txt', 'text/plain', 5)
    assert download_tokens.get(token['token'])['path'] == path

    token2 = download_tokens.create(path, 'token-test.txt', 'text/plain', 5)
    token2_entry = token2['token']
    # Force expiry (min TTL is 30s, so mutate stored entry for test).
    with download_tokens._LOCK:
        download_tokens._TOKENS[token2_entry]['expiresAt'] = time.time() - 1
    assert download_tokens.get(token2_entry) is None
    if os.path.exists(path):
        os.remove(path)


def test_cleanup_removes_expired_files(monkeypatch):
    monkeypatch.setenv('DOWNLOAD_TTL_HOURS', '0')
    monkeypatch.setenv('CLEANUP_INTERVAL_SECONDS', '60')
    folder = os.path.join(common.ensure_download_dir(), 'cleanup-test')
    os.makedirs(folder, exist_ok=True)
    target = os.path.join(folder, 'old.bin')
    with open(target, 'wb') as handle:
        handle.write(b'x')
    old = time.time() - 3600
    os.utime(target, (old, old))
    os.utime(folder, (old, old))

    result = cleanup.cleanup_old_downloads()
    assert result['removed'] >= 1
    assert not os.path.exists(folder)


def test_service_error_does_not_leak_internal_detail():
    err = ServiceError('Public message', 'secret internal detail', status_code=503)
    assert err.public_message == 'Public message'
    assert err.internal_message == 'secret internal detail'
    assert err.status_code == 503

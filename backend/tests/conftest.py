import os
import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

# Keep tests deterministic and offline.
os.environ.setdefault('ALLOWED_HOSTS', '*')
os.environ.setdefault('CORS_ORIGINS', 'http://testserver')
os.environ.setdefault('ENABLE_BACKGROUND_CLEANUP', 'false')
os.environ.setdefault('METRICS_TOKEN', '')
os.environ.setdefault('RATE_LIMIT_INFO_PER_MINUTE', '1000')
os.environ.setdefault('RATE_LIMIT_DOWNLOADS_PER_MINUTE', '1000')
os.environ.setdefault('YOUTUBE_REQUEST_DELAY', '0')
os.environ.setdefault('YOUTUBE_RETRY_BACKOFF', '0')

from fastapi.testclient import TestClient  # noqa: E402

from main import app  # noqa: E402
from monitoring import metrics  # noqa: E402
from rate_limit import limiter  # noqa: E402
from services import common  # noqa: E402


@pytest.fixture(autouse=True)
def reset_app_state(monkeypatch):
    original_limits = (limiter.info_limit, limiter.download_limit)
    monkeypatch.setenv('YOUTUBE_MODE', 'ytdlp')
    monkeypatch.delenv('YOUTUBE_API_KEY', raising=False)
    limiter.reset()
    metrics.reset()
    yield
    limiter.reset()
    metrics.reset()
    limiter.info_limit, limiter.download_limit = original_limits


@pytest.fixture
def client(tmp_path, monkeypatch):
    download_dir = tmp_path / 'downloads'
    download_dir.mkdir()
    monkeypatch.setattr(common, 'DOWNLOAD_DIR', str(download_dir))
    with TestClient(app) as test_client:
        yield test_client

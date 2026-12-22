# Downly — Instagram & YouTube Video Downloader

Downly is a React + Vite frontend backed by a FastAPI service. Paste a public Instagram or YouTube URL, preview the video, choose MP4/MP3 and quality, then stream the real file to your computer.

## 1. Overview

- Supports YouTube videos and Shorts, and Instagram Reels, videos and posts that contain video.
- Real extraction with `yt-dlp` (YouTube) and `Instaloader` (Instagram); real conversion with FFmpeg.
- Short-lived, single-file download tokens; no full-file Blob in the browser.
- Per-IP rate limiting, automatic download cleanup, structured request logging and health/metrics endpoints.
- Download history stays in browser `localStorage` (`downly-history`).

## 2. Technology stack

| Layer | Technologies |
| --- | --- |
| Frontend | React 18, Vite 6, React Router 6, lucide-react, Vitest + React Testing Library |
| Backend | Python 3.13, FastAPI, Uvicorn, `yt-dlp`, `Instaloader`, FFmpeg, pytest |
| Deployment | Docker Compose, nginx (SPA + `/api/` proxy), Caddy 2 (HTTP / automatic HTTPS) |

## 3. Architecture

```text
Browser ── HTTPS/HTTP ──> Caddy ──> nginx (frontend static + /api/ proxy) ──> FastAPI
                                                                                 │
                                                                     yt-dlp / Instaloader / FFmpeg
                                                                                 │
                                                                  download-data volume (temporary files)
```

The included deployment serves the frontend and API from **one origin** (`/api`), avoiding CORS and mixed-content issues. `GET /api/videos/info` returns normalized metadata; `POST /api/downloads` prepares the file on the server and returns a short-lived token URL; `GET /api/downloads/{token}` streams the file from disk using `FileResponse`.

## 4. Prerequisites

- Local development: Python 3.11+ (3.13 recommended), Node.js 20+, npm, FFmpeg on `PATH`.
- Docker deployment: Docker Engine with Compose v2, FFmpeg is installed inside the backend image.
- Automatic HTTPS: a DNS record pointing at your server and ports 80/443 open.

## 5. Environment configuration

There are two separate environment files with one clear source of truth per mode:

| File | Used by | Purpose |
| --- | --- | --- |
| `.env.example` → `.env` | Docker Compose / production | All deployment, rate-limit, cleanup, storage, logging and media settings |
| `backend/.env.example` → `backend/.env` | Local backend only | Local backend settings loaded explicitly by `backend/config.py` |
| `.env.local` | Local frontend only | `VITE_USE_MOCK` and `VITE_API_BASE_URL` |

`.env` files are never loaded implicitly by Python or Docker images: `backend/config.py` loads `backend/.env`, Docker Compose reads the root `.env`, and Vite reads `.env.local` / `.env` for `VITE_*` variables.

### Root `.env` variables (Docker / production)

| Variable | Default | Purpose |
| --- | --- | --- |
| `PORT` | `80` | Public HTTP port published by Caddy |
| `HTTPS_PORT` | `443` | Public HTTPS port published by Caddy |
| `CADDYFILE` | `./Caddyfile.http` | Caddy config (`./Caddyfile.https` for automatic HTTPS) |
| `DOMAIN` | empty | Domain name used by `Caddyfile.https` |
| `ACME_EMAIL` | `admin@example.com` | Let's Encrypt account email |
| `ALLOWED_HOSTS` | `*` | Comma-separated `Host` headers accepted by FastAPI |
| `CORS_ORIGINS` | `http://localhost` | Origins allowed for split-host API access |
| `RATE_LIMIT_WINDOW_SECONDS` | `60` | Sliding window length in seconds |
| `RATE_LIMIT_INFO_PER_MINUTE` | `30` | Metadata lookups per client IP per window (`0` disables) |
| `RATE_LIMIT_DOWNLOADS_PER_MINUTE` | `5` | Download operations per client IP per window (`0` disables) |
| `DOWNLOAD_TTL_HOURS` | `24` | Delete generated job folders older than this |
| `DOWNLOAD_MAX_MB` | `1024` | Maximum total size of generated files |
| `CLEANUP_INTERVAL_SECONDS` | `3600` | Background cleanup interval (`>= 60`) |
| `ENABLE_BACKGROUND_CLEANUP` | `true` | Enable/disable the periodic cleanup thread |
| `DOWNLOAD_TOKEN_TTL_SECONDS` | `600` | Lifetime of short-lived download token URLs (`>= 30`) |
| `METRICS_TOKEN` | empty | Optional token for `/api/metrics` (`X-Metrics-Token` header) |
| `LOG_LEVEL` | `INFO` | Python log level (`DEBUG`, `INFO`, `WARNING`, `ERROR`) |
| `FFMPEG_PATH` | empty | Optional explicit FFmpeg binary path (fallback: `PATH`) |
| `INSTAGRAM_USERNAME` / `INSTAGRAM_PASSWORD` | empty | Optional Instagram credentials |
| `YOUTUBE_COOKIES_FILE` | empty | Optional Netscape cookie file inside the container, e.g. `/app/cookies/youtube.txt` |
| `YOUTUBE_COOKIES_FROM_BROWSER` | empty | Optional browser profile for `yt-dlp` cookies |
| `BACKEND_CPU_LIMIT` / `BACKEND_MEMORY_LIMIT` | `1.0` / `1G` | Backend container resource limits |
| `FRONTEND_CPU_LIMIT` / `FRONTEND_MEMORY_LIMIT` | `0.50` / `256M` | Frontend container resource limits |
| `CADDY_CPU_LIMIT` / `CADDY_MEMORY_LIMIT` | `0.50` / `256M` | Caddy container resource limits |

### Backend `.env` variables (local development)

`TRUST_PROXY_HEADERS` is also available (default `false`; Compose sets `true` automatically) and `FFMPEG_BINARY` is kept as a legacy alias for `FFMPEG_PATH`.

### Frontend variables

| Variable | Default | Purpose |
| --- | --- | --- |
| `VITE_USE_MOCK` | `false` | Set `true` only for UI-only demos |
| `VITE_API_BASE_URL` | `http://localhost:8000/api` (dev), `/api` (prod) | API base URL |

## 6. Local installation and startup

```bash
cd C:\360prt\downly

# Backend
cd backend
python -m pip install -r requirements-dev.txt
cp .env.example .env          # optional local settings
python -m uvicorn main:app --host 127.0.0.1 --port 8000
```

In a second terminal:

```bash
cd C:\360prt\downly
npm install
# .env.local already sets VITE_USE_MOCK=false and VITE_API_BASE_URL=http://localhost:8000/api
npm run dev
```

Open `http://localhost:5173`.

FFmpeg is required for MP3 conversion and 1080p YouTube merges. It is discovered via `FFMPEG_PATH` (or legacy `FFMPEG_BINARY`), `PATH`, `/usr/bin/ffmpeg`, `/usr/local/bin/ffmpeg`, and `/opt/homebrew/bin/ffmpeg`. If missing, `/api/health` reports `ffmpegAvailable: false` and MP3 requests return a clear configuration error.

## 7. Docker setup

```bash
cd C:\360prt\downly
cp .env.example .env
docker compose up -d --build
```

Open `http://localhost` (or `http://your-server-ip`) and check health:

```bash
curl http://localhost/api/health
```

### Enable HTTPS

Point a domain at the server, open ports 80 and 443, then set in `.env`:

```env
CADDYFILE=./Caddyfile.https
DOMAIN=downly.example.com
ACME_EMAIL=you@example.com
```

Then run:

```bash
docker compose up -d --build
```

Caddy obtains and renews a Let's Encrypt certificate automatically; `Caddyfile.https` adds HSTS and security headers.

### Docker security and volumes

- Backend runs as a dedicated non-root `appuser`; nginx master runs as root only to bind port 80 while worker processes run as `nginx`.
- `no-new-privileges: true` and `cap_drop: ALL` are applied to the backend; CPU/memory limits are configurable.
- Only Caddy publishes host ports; backend and frontend use `expose` only.
- `.env`, Git history, tests, `cookies/*`, caches, logs and generated media are excluded from build contexts.
- Generated files live in the named `download-data` volume mounted at `/app/downloads` (owned by `appuser`), so they persist across container restarts but are removed by automatic cleanup or by `docker compose down -v`.
- One Uvicorn worker is intentional: the rate limiter, token store and cleanup scheduler are in-process. For multi-worker or multi-host deployments, replace them with shared stores (for example Redis) and an external scheduled cleanup job.

### Split deployment

A static host cannot run FastAPI. Build the frontend with `VITE_API_BASE_URL=https://your-api-domain/api` and set `CORS_ORIGINS=https://your-frontend-domain` on the API host.

## 8. API endpoints

| Method | Endpoint | Purpose |
| --- | --- | --- |
| GET | `/api/health` | Public health check: status, version, FFmpeg, storage, active tokens |
| GET | `/api/metrics` | Aggregate request stats, rate-limit counters, cleanup stats (optional `X-Metrics-Token`) |
| GET | `/api/videos/info?url=...` | Read public metadata without downloading |
| POST | `/api/downloads` | Prepare a file and return a short-lived `downloadUrl` |
| GET | `/api/downloads/{download_id}` | Stream a prepared file; returns `404` if expired or unknown |
| GET | `/api/download?url=...&format=...` | Legacy direct download-and-stream link |

Example `POST /api/downloads` body:

```json
{
  "url": "https://www.youtube.com/watch?v=jNQXAC9IVRw",
  "format": "mp4",
  "quality": "360p",
  "title": "Me at the zoo"
}
```

Response:

```json
{
  "downloadId": "<random-token>",
  "fileName": "Me at the zoo.mp4",
  "sizeBytes": 1234567,
  "format": "mp4",
  "quality": "360p",
  "downloadUrl": "/api/downloads/<random-token>",
  "expiresAt": "2026-12-22T18:00:00+00:00"
}
```

`format` accepts `mp4` or `mp3`; `quality` accepts a resolution such as `720p` or an audio bitrate such as `192 kbps` (normalized with FFmpeg `-b:a 192k`). Image-only Instagram posts return `formats: []` and `POST /api/downloads` rejects them with a safe error.

## 9. Rate limiting

Per-client-IP sliding windows protect `GET /api/videos/info`, `POST /api/downloads`, `GET /api/downloads/{id}` and `GET /api/download`. Defaults: 30 metadata requests and 5 download operations per 60 seconds. Responses include `X-RateLimit-Limit`, `X-RateLimit-Remaining` and `X-RateLimit-Reset`; exceeded limits return `429` with `Retry-After`. Rejections are logged with a hashed client identifier (no raw IP in rate-limit logs).

One browser download consumes two download-scope requests (preparing the token and streaming the file), so the default of 5 allows about two downloads per minute per IP.

`TRUST_PROXY_HEADERS` defaults to `false` locally and is set to `true` in Docker Compose. Only enable it behind a trusted reverse proxy that sets `X-Forwarded-For`; otherwise clients can spoof their IP. Set a limit to `0` to disable that scope.

## 10. Automatic download cleanup

`backend/services/cleanup.py` removes generated files using:

- TTL (`DOWNLOAD_TTL_HOURS`, default 24 hours) based on file/folder modification time.
- Storage cap (`DOWNLOAD_MAX_MB`, default 1024 MB), removing oldest inactive entries first.
- Startup cleanup, one periodic background thread (guarded against duplicates), and on-demand cleanup before each new download.

Deletions are restricted to paths strictly inside `common.DOWNLOAD_DIR` (resolved with `os.path.abspath`), symlinks are not traversed, and files currently being streamed are protected via `mark_active` / `unmark_active`. Individual deletion failures are logged and never break a download request. Results are reported in `/api/health`, `/api/metrics` and Docker logs.

## 11. FFmpeg configuration

MP3 conversion and 1080p YouTube merges need FFmpeg. Set `FFMPEG_PATH` for a custom binary location; otherwise PATH and common Linux/macOS locations are checked. Missing FFmpeg produces `ffmpegAvailable: false` in `/api/health` and a safe `502` configuration message for MP3 requests. Fixed MP3 bitrates are passed as `-b:a <kbps>k` with validated values in `{64, 96, 128, 160, 192, 256, 320}`.

## 12. Running tests

Backend (62 tests, offline — external services are mocked):

```bash
cd C:\360prt\downly\backend
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

Frontend (16 tests, Vitest + React Testing Library):

```bash
cd C:\360prt\downly
npm test
```

Production build and Python syntax check:

```bash
cd C:\360prt\downly
npm run build
python -m compileall -q backend
```

Tests cover URL validation, rate limiting, cleanup (expiration, cap, invalid paths, locked files, duplicate workers), image-only/video/carousel Instagram posts, YouTube bitrate parsing, FFmpeg discovery and bitrate arguments, short-lived token safety, stale lookup cancellation, preview clearing, image-only UI, and download error/loading states.

## 13. Production deployment guidance

- Use HTTPS (`Caddyfile.https`) and restrict `ALLOWED_HOSTS` to your domain.
- Set `METRICS_TOKEN` and do not expose `/api/metrics` publicly without it.
- Set `TRUST_PROXY_HEADERS=true` only behind your own reverse proxy; never from untrusted networks.
- Place real YouTube cookies in `./cookies` (git-ignored) and set `YOUTUBE_COOKIES_FILE=/app/cookies/<file>` only if bot checks persist.
- Monitor `/api/health` and container healthchecks; collect Docker stdout/stderr logs centrally.
- For horizontal scaling, move the rate limiter, token store and cleanup scheduler to shared infrastructure and run one cleanup job.

## 14. Structured logging and monitoring

Python standard logging is configured in `backend/logging_utils.py` with `LOG_LEVEL`, JSON-safe key/value messages and a `request_id` correlation ID (accepting `X-Request-Id` or generating a short random ID, returned in the response header). Logs include method, path (never full query strings), status, duration, extraction/download outcomes, cleanup results, and rate-limit rejections. Cookies, credentials, `Authorization` headers and sensitive URL query parameters are never logged.

## 15. Security and privacy notes

- URLs you paste **are sent to the Downly backend** to fetch metadata and prepare downloads. Extraction and conversion happen on the server.
- Downloaded files may temporarily exist on server storage in the `download-data` volume and are automatically removed according to `DOWNLOAD_TTL_HOURS` / `DOWNLOAD_MAX_MB`.
- Download history (title, platform, format, quality, size, date, status) is stored **locally in your browser** under `downly-history`; theme preference is under `downly-theme`. The server does not store your history.
- Server logs contain request metadata (request ID, method, API path, status, duration) and sanitized error types, not full URLs, cookies or credentials.
- Only an exact allowlist of YouTube/Instagram hosts is accepted; URL credentials, unusual ports, non-http(s) schemes, control characters, localhost and IP hosts are rejected.
- Download tokens are random, short-lived (`DOWNLOAD_TOKEN_TTL_SECONDS`), scoped to files inside the configured download directory, and cannot address arbitrary paths.
- Only download content you own or have clear permission to save, and respect each platform's terms of service.

## 16. Known limitations

- Public, non-bot-protected content works best. YouTube may challenge server IP addresses; optional cookies can help.
- Instagram private or login-only posts require valid credentials in env vars (never commit them).
- Image-only Instagram posts and carousels without video have no MP4/MP3 download options.
- Rate limiting, tokens and cleanup are in-process and therefore single-instance only.
- Playback progress is shown while the API prepares the file; byte-level progress depends on the browser's native download or File System Access API support.

## 17. Generated media in Git history

Four accidentally generated files (two `.mp4` and two `.txt` metadata files under a malformed `backend/C：…` path) were present in the initial commit `5c18e44`. They are removed from the current tree/index in the pending changes, and `.gitignore` / `.dockerignore` now exclude generated media, partial files, caches and logs.

Because `main` is shared with `origin/main`, history was **not** rewritten. To purge the files from past commits (which changes commit hashes), coordinate with collaborators first:

1. Announce a maintenance window and ask everyone to stop pushing and clone fresh afterwards.
2. Back up the repository.
3. Run `git filter-repo --path 'backend/C：*' --invert-paths` (or `git filter-repo --path-glob '*.mp4' --path-glob '*.txt' --invert-paths` scoped carefully).
4. Verify `git log --all --name-only | grep -E '\.(mp4|mp3)$'` is empty.
5. Force-push only with explicit team approval: `git push --force-with-lease --all origin`.

## Folder structure

```text
downly/
├── index.html
├── package.json
├── vitest.config.js
├── .env.example                # Docker/production variables
├── .env.local                  # Local frontend dev settings
├── Dockerfile                  # Frontend build + nginx
├── docker-compose.yml          # Caddy + frontend + backend
├── nginx.conf
├── Caddyfile.http
├── Caddyfile.https
├── cookies/                    # Optional YouTube cookie files
├── README.md
├── public/thumbs/              # Local SVG fallback thumbnails
├── backend/
│   ├── main.py                 # FastAPI app, routes, middleware
│   ├── config.py               # Local .env loading
│   ├── errors.py               # Public/internal error separation
│   ├── download_tokens.py      # Short-lived file tokens
│   ├── logging_utils.py        # Request-correlated logging
│   ├── rate_limit.py           # Sliding-window limiter
│   ├── monitoring.py           # Request metrics
│   ├── requirements.txt
│   ├── requirements-dev.txt
│   ├── pytest.ini
│   ├── Dockerfile
│   ├── .env.example
│   ├── downloads/              # Generated files (volume-backed in Docker)
│   ├── tests/
│   │   ├── test_api.py
│   │   ├── test_services.py
│   │   └── test_hardening.py
│   └── services/
│       ├── common.py           # URL validation, naming, FFmpeg discovery
│       ├── cleanup.py          # Retention + storage cap
│       ├── instagram_service.py
│       └── youtube_service.py
└── src/
    ├── main.jsx
    ├── App.jsx
    ├── components/
    ├── context/
    ├── data/mockData.js
    ├── hooks/
    ├── pages/
    ├── services/
    │   ├── api.js              # Token-based streaming download flow + mock switch
    │   └── mockApi.js
    ├── styles/
    ├── utils/
    └── test/                   # Vitest + React Testing Library specs
```

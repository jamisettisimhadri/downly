# Downly — Instagram & YouTube Video Downloader

A production-style React frontend backed by a small FastAPI service. Paste a real public Instagram or YouTube video URL, preview it, choose MP4/MP3 and quality, then download the actual file to your computer.

## Quick start

Terminal 1 — start the API:

```bash
cd downly/backend
python -m pip install -r requirements.txt   # only if packages are missing
python -m uvicorn main:app --host 127.0.0.1 --port 8000
```

Terminal 2 — start the frontend:

```bash
cd downly
npm install
npm run dev
```

Open `http://localhost:5173`. The frontend is already configured to call `http://localhost:8000/api` via `.env.local`.

FFmpeg is required for MP3 extraction and 1080p YouTube merges. The backend looks for `ffmpeg` on PATH and at `C:\Users\simha\AppData\Local\Microsoft\WinGet\Links\ffmpeg.exe`.

## Deployment (Docker)

The included setup serves the React app and the FastAPI service from **one origin** with nginx, so there are no CORS or mixed-content issues. You need a Linux server with Docker and Docker Compose installed and a domain pointed at it.

```bash
cd downly
cp .env.example .env          # optional: set credentials / public port
docker compose up -d --build
```

Open `http://your-server-ip` (or your domain). Check the API with `curl http://your-server-ip/api/health`.

Details:

- Frontend is built with `VITE_API_BASE_URL=/api` automatically in the container, so all requests go through nginx to the backend.
- `nginx.conf` proxies `/api/` to `http://backend:8000`, allows 500 MB uploads and keeps long-lived download connections open.
- Downloaded files are stored in the `download-data` Docker volume.
- Put optional cookie files in `./cookies` and reference them as `/app/cookies/<file>` in `YOUTUBE_COOKIES_FILE`.
- Set `CORS_ORIGINS` only if you also call the API from a different domain.
- Stop with `docker compose down`; view logs with `docker compose logs -f`.

For HTTPS, put a reverse proxy such as Caddy or Traefik in front, or terminate TLS at your cloud load balancer. Caddy example (`Caddyfile` on the host):

```caddyfile
your-domain.com {
    reverse_proxy localhost:80
}
```

### Split deployment (Vercel frontend + separate API)

Build the frontend with `VITE_API_BASE_URL=https://your-api-domain/api` and set `CORS_ORIGINS=https://your-frontend-domain` on the API. The API host must have Python, `yt-dlp`, `instaloader` and `ffmpeg` available — platforms that only run static sites cannot host the backend.

## What is included

- Modern dark SaaS UI (`#0B0F19`, `#151B2B`, `#8B5CF6`) with a working light-theme toggle.
- Responsive landing page with navigation, hero, clipboard paste, URL validation, platform cards, supported platforms, features, how-it-works, FAQ and CTA.
- Real video preview from the API: thumbnail, title, platform, duration, author, views, formats and quality options.
- Real file downloads with live network progress, success/error toasts and history updates.
- Download history with sample entries, statistics, search, filters, empty states and localStorage persistence.
- A mock mode for UI-only demos (`VITE_USE_MOCK=true`), with realistic sample data.

## Folder structure

```text
downly/
├── index.html
├── package.json
├── vite.config.js
├── .env.local                  # VITE_USE_MOCK=false, API base URL
├── .env.example                # Docker deployment variables
├── Dockerfile                  # Frontend build + nginx
├── docker-compose.yml
├── nginx.conf
├── cookies/                    # Optional YouTube cookie files
├── README.md
├── public/thumbs/              # Local SVG fallback thumbnails
├── backend/
│   ├── main.py                 # FastAPI app, CORS, endpoints
│   ├── requirements.txt
│   ├── Dockerfile
│   ├── .env.example            # Optional Instagram/YouTube credentials
│   ├── downloads/              # Files created by downloads
│   └── services/
│       ├── common.py           # URL helpers, file naming, FFmpeg discovery
│       ├── instagram_service.py# Instaloader lookup + download
│       └── youtube_service.py  # yt-dlp lookup + download
└── src/
    ├── main.jsx
    ├── App.jsx
    ├── components/             # Reusable UI components
    ├── context/                # Theme, toast and history providers
    ├── data/mockData.js        # Sample data used in mock mode
    ├── hooks/                  # Lookup, download and history logic
    ├── pages/                  # Home, History, 404
    ├── services/
    │   ├── api.js              # HTTP calls + fallback mock switch
    │   └── mockApi.js          # Mock lookup + simulated progress
    ├── styles/                 # Base, layout, components, pages CSS
    └── utils/                  # URL validation and date formatting
```

## API endpoints

| Method | Endpoint | Purpose |
| --- | --- | --- |
| GET | `/api/health` | Health check |
| GET | `/api/videos/info?url=...` | Read public video metadata without downloading |
| POST | `/api/downloads` | Download a video/audio file and stream it back |
| GET | `/api/download?url=...&format=...` | Direct download link used as a browser fallback |

Example download body:

```json
{
  "url": "https://www.youtube.com/watch?v=jNQXAC9IVRw",
  "format": "mp4",
  "quality": "360p",
  "title": "Me at the zoo"
}
```

`format` accepts `mp4` or `mp3`; `quality` accepts a resolution such as `720p` or an audio bitrate such as `192 kbps`.

## YouTube access

The backend tries several YouTube player clients (`web_embedded`, `mweb`, `android`, `tv`, `ios`, `web_safari`) when the default web client is challenged with "Sign in to confirm you're not a bot". If a video still requires a signed-in session, copy `backend/.env.example` to `backend/.env` and set either `YOUTUBE_COOKIES_FILE` (a Netscape-format cookies file) or `YOUTUBE_COOKIES_FROM_BROWSER` (for example `chrome`), then restart the API. Never commit real cookies.

## Instagram access

Instaloader can read many public posts anonymously. If Instagram blocks a request, copy `backend/.env.example` to `backend/.env`, set `INSTAGRAM_USERNAME` and `INSTAGRAM_PASSWORD`, then restart the API. Never commit real credentials.

## Browser save fallback

After a successful download the success toast includes a **Save again** link that points directly at `GET /api/download`. Use it if the browser blocks the automatic file save. Download history is scoped to the exact origin you opened (for example `http://localhost:5173` and `http://127.0.0.1:5173` have separate localStorage).

## Switching back to mock data

Create `.env.local` with:

```env
VITE_USE_MOCK=true
```

Sample YouTube links then open cinematic sample data and downloads are simulated without contacting the backend. Restart `npm run dev` after changing env files.

## Notes

- Only download content you own or have clear permission to save, and respect each platform's terms of service.
- Download history is stored in the browser under `downly-history`; the theme preference is stored under `downly-theme`.
- Files produced by the API remain in `backend/downloads/`.

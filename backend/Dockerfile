# yt-dlp 2026.12.x challenge solvers need Node.js >=22; Debian trixie's apt
# package is 20.x and is rejected as unsupported.
FROM node:24-trixie-slim AS nodejs
FROM python:3.13-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

# FFmpeg merges video/audio and converts MP3; Node.js supplies the JavaScript
# runtime yt-dlp needs for YouTube challenge solving (with yt-dlp-ejs).
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*
COPY --from=nodejs /usr/local/bin/node /usr/local/bin/node

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

RUN addgroup --system appgroup \
    && adduser --system --ingroup appgroup --home /app --no-create-home appuser \
    && mkdir -p /app/downloads \
    && chown -R appuser:appgroup /app

USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/api/health', timeout=3)"

# Keep one worker: the rate limiter and cleanup scheduler are in-process.
# Respect Render's injected PORT env var while defaulting to 8000 for Docker Compose.
CMD ["sh", "-c", "exec uvicorn main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1"]

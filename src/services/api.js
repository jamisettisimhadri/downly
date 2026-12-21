import { fetchMockVideoInfo, simulateDownload } from './mockApi';
import { detectContentType, detectPlatform } from '../utils/url';

/**
 * Single integration point for the backend.
 *
 * With VITE_USE_MOCK=false this talks to the FastAPI service in ./backend.
 * No UI component imports the mock or HTTP implementation directly.
 */

const USE_MOCK = import.meta.env.VITE_USE_MOCK === 'true';
// In development Vite proxies nothing by default, so call the local API directly.
// In production the default is a same-origin /api path (nginx reverse proxy).
const DEFAULT_BASE_URL = import.meta.env.DEV ? 'http://localhost:8000/api' : '/api';
const BASE_URL = (import.meta.env.VITE_API_BASE_URL || DEFAULT_BASE_URL).replace(/\/$/, '');

const FALLBACK_THUMBNAILS = {
  'YouTube Video': '/thumbs/kyoto.svg',
  'YouTube Shorts': '/thumbs/food.svg',
  'Instagram Reel': '/thumbs/city.svg',
  'Instagram Post': '/thumbs/studio.svg',
  'Instagram Video': '/thumbs/behind.svg',
};

function errorMessage(data, status) {
  const detail = data?.detail || data?.message;
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) return detail.map((item) => item.msg || JSON.stringify(item)).join('; ');
  return `Request failed (${status}).`;
}

async function parseResponse(response) {
  const data = await response.json().catch(() => null);
  if (!response.ok) throw new Error(errorMessage(data, response.status));
  return data;
}

function normalizeOptions(options, fallback) {
  const list = Array.isArray(options) ? options.filter((item) => item?.label) : [];
  return list.length ? list : fallback;
}

function normalizeVideoInfo(data, url) {
  const platform = data?.platform || detectPlatform(url) || 'youtube';
  const type = data?.type || detectContentType(url, platform);
  const thumbnail = /^https?:\/\//i.test(data?.thumbnail || '')
    ? data.thumbnail
    : FALLBACK_THUMBNAILS[type] || FALLBACK_THUMBNAILS['YouTube Video'];

  return {
    id: data?.id || `${platform}-${Date.now()}`,
    platform,
    platformLabel: data?.platformLabel || (platform === 'youtube' ? 'YouTube' : 'Instagram'),
    type,
    title: data?.title || 'Untitled video',
    author: data?.author || 'Unknown',
    duration: data?.duration || '0:00',
    durationSeconds: Number(data?.durationSeconds || 0),
    views: data?.views || '—',
    published: data?.published || 'Recently',
    thumbnail,
    formats: Array.isArray(data?.formats) && data.formats.length
      ? data.formats.filter((item) => typeof item === 'string')
      : ['mp4'],
    qualities: normalizeOptions(data?.qualities, [{ label: 'Original', size: '—', note: 'Source quality' }]),
    audioBitrates: normalizeOptions(data?.audioBitrates, [
      { label: '192 kbps', size: '—', note: 'Audio' },
    ]),
    sourceUrl: url,
  };
}

function formatBytes(bytes) {
  if (!bytes) return '—';
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function fileNameFrom(response, payload) {
  const disposition = response.headers.get('content-disposition') || '';
  const utf8 = disposition.match(/filename\*=UTF-8''([^;]+)/i);
  if (utf8) {
    try { return decodeURIComponent(utf8[1]); } catch { /* fall through */ }
  }
  const plain = disposition.match(/filename="?([^";]+)"?/i);
  if (plain?.[1]) return plain[1].trim();
  const safeTitle = (payload.title || 'downly-video').replace(/[^\w\s-]/g, '').trim().slice(0, 80);
  return `${safeTitle || 'downly-video'}.${payload.format}`;
}

function saveBlob(blob, fileName) {
  const objectUrl = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = objectUrl;
  anchor.download = fileName;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  setTimeout(() => URL.revokeObjectURL(objectUrl), 1500);
}

async function httpDownload(payload, onProgress) {
  const response = await fetch(`${BASE_URL}/downloads`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });

  if (!response.ok) {
    const data = await response.json().catch(() => null);
    throw new Error(errorMessage(data, response.status));
  }

  const contentLength = Number(response.headers.get('content-length') || 0);
  let received = 0;
  let blob;

  if (response.body?.getReader) {
    const reader = response.body.getReader();
    const chunks = [];
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      chunks.push(value);
      received += value.length;
      if (contentLength) onProgress?.(Math.min(95, Math.round((received / contentLength) * 95)));
    }
    blob = new Blob(chunks);
  } else {
    blob = await response.blob();
  }

  const fileName = fileNameFrom(response, payload);
  saveBlob(blob, fileName);
  onProgress?.(100);

  const params = new URLSearchParams({
    url: payload.url,
    format: payload.format,
  });
  if (payload.quality) params.set('quality', payload.quality);
  if (payload.title) params.set('title', payload.title);

  return {
    id: `dl-${Date.now()}`,
    fileName,
    quality: payload.quality,
    size: formatBytes(Number(response.headers.get('x-download-size')) || blob.size),
    fallbackUrl: `${BASE_URL}/download?${params.toString()}`,
  };
}

export async function getVideoInfo(url) {
  if (USE_MOCK) return fetchMockVideoInfo(url);

  const response = await fetch(`${BASE_URL}/videos/info?url=${encodeURIComponent(url)}`);
  const data = await parseResponse(response);
  return normalizeVideoInfo(data, url);
}

/**
 * @param {object} payload  { url, videoId, title, format, quality, size }
 * @param {(progress:number)=>void} onProgress
 */
export async function downloadVideo(payload, onProgress) {
  if (USE_MOCK) return simulateDownload(payload, onProgress);
  return httpDownload(payload, onProgress);
}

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
// In production the default is a same-origin /api path (nginx/Caddy reverse proxy).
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

function normalizeOptions(options, fallback, { allowEmpty = false } = {}) {
  if (Array.isArray(options)) {
    const list = options.filter((item) => item?.label);
    if (list.length || allowEmpty) return list;
  }
  return fallback;
}

function normalizeVideoInfo(data, url) {
  const platform = data?.platform || detectPlatform(url) || 'youtube';
  const type = data?.type || detectContentType(url, platform);
  const thumbnail = /^https?:\/\//i.test(data?.thumbnail || '')
    ? data.thumbnail
    : FALLBACK_THUMBNAILS[type] || FALLBACK_THUMBNAILS['YouTube Video'];

  const allowedFormats = ['jpg', 'mp4', 'mp3'];
  const formats = Array.isArray(data?.formats)
    ? data.formats.filter((item) => allowedFormats.includes(item))
    : (data?.embedUrl ? [] : ['mp4']);
  const hasFormats = formats.length > 0;

  const mediaItems = Array.isArray(data?.mediaItems)
    ? data.mediaItems
      .filter((item) => item && (item.kind === 'image' || item.kind === 'video'))
      .map((item, index) => {
        const itemFormats = Array.isArray(item.formats)
          ? item.formats.filter((entry) => allowedFormats.includes(entry))
          : item.kind === 'image' ? ['jpg'] : ['mp4'];
        return {
          index: Number.isInteger(item.index) ? item.index : index,
          kind: item.kind,
          title: item.title || `${index + 1}`,
          formats: itemFormats,
          qualities: normalizeOptions(item.qualities, [], { allowEmpty: true }),
          audioBitrates: normalizeOptions(item.audioBitrates, [], { allowEmpty: true }),
          thumbnail: /^https?:\/\//i.test(item.thumbnail || '') ? item.thumbnail : thumbnail,
          duration: item.duration || '—',
          views: item.views || '—',
        };
      })
    : [];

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
    formats,
    qualities: normalizeOptions(
      data?.qualities,
      formats.includes('mp4') || formats.includes('mp3')
        ? [{ label: 'Original', size: '—', note: 'Source quality' }]
        : [],
      { allowEmpty: !formats.includes('mp4') && !formats.includes('mp3') },
    ),
    audioBitrates: normalizeOptions(
      data?.audioBitrates,
      formats.includes('mp3') ? [{ label: '192 kbps', size: '—', note: 'Audio' }] : [],
      { allowEmpty: !formats.includes('mp3') },
    ),
    mediaItems,
    isCarousel: Boolean(data?.isCarousel) || mediaItems.length > 1,
    embedUrl: typeof data?.embedUrl === 'string' ? data.embedUrl : '',
    watchUrl: typeof data?.watchUrl === 'string' ? data.watchUrl : '',
    availabilityMode: typeof data?.availabilityMode === 'string' ? data.availabilityMode : '',
    availabilityNotice: typeof data?.availabilityNotice === 'string' ? data.availabilityNotice : '',
    sourceUrl: url,
  };
}

function formatBytes(bytes) {
  if (!bytes) return '—';
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function suggestedFileName(payload) {
  const format = ['mp3', 'jpg'].includes(payload.format) ? payload.format : 'mp4';
  const base = (payload.title || payload.videoId || 'downly-video')
    .replace(/[<>:"/\\|?*]+/g, ' ')
    .replace(/[^\w\s-]/g, '')
    .replace(/\s+/g, ' ')
    .trim()
    .slice(0, 80) || 'downly-video';
  return `${base}.${format}`;
}

function canSaveToDisk() {
  return typeof window !== 'undefined' && typeof window.showSaveFilePicker === 'function';
}

function cancelledError() {
  const error = new Error('Download cancelled.');
  error.name = 'DownloadCancelledError';
  return error;
}

async function requestSaveLocation(payload) {
  const fileName = suggestedFileName(payload);
  const isAudio = payload.format === 'mp3';

  try {
    const handle = await window.showSaveFilePicker({
      suggestedName: fileName,
      types: [{
        description: isAudio ? 'MP3 audio' : payload.format === 'jpg' ? 'JPG image' : 'MP4 video',
        accept: {
          [isAudio ? 'audio/mpeg' : payload.format === 'jpg' ? 'image/jpeg' : 'video/mp4']:
            [`.${isAudio ? 'mp3' : payload.format === 'jpg' ? 'jpg' : 'mp4'}`],
        },
      }],
    });
    return { handle, fileName };
  } catch (error) {
    if (error?.name === 'AbortError') throw cancelledError();
    throw new Error('Your browser could not open the save dialog. Use Save again if needed.');
  }
}

async function writeResponseToDisk(handle, response, onProgress, signal) {
  const writable = await handle.createWritable();
  const total = Number(response.headers.get('content-length') || 0);
  let received = 0;

  try {
    if (response.body?.getReader) {
      const reader = response.body.getReader();
      for (;;) {
        if (signal?.aborted) throw cancelledError();
        const { done, value } = await reader.read();
        if (done) break;
        await writable.write(value);
        received += value.length;
        if (total) onProgress?.(Math.min(99, Math.round((received / total) * 99)));
      }
    } else {
      const buffer = await response.arrayBuffer();
      if (signal?.aborted) throw cancelledError();
      await writable.write(buffer);
      received = buffer.byteLength;
    }
    await writable.close();
  } catch (error) {
    try { await writable.abort?.(); } catch { /* ignore cleanup failure */ }
    if (signal?.aborted || error?.name === 'AbortError') throw cancelledError();
    throw error;
  }

  return received;
}

async function openDirectDownload(url, fileName) {
  // Use fetch + Blob URL to download without navigating the page.
  // This handles both direct URLs and API endpoint URLs (e.g. /api/downloads/{id}).
  try {
    const response = await fetch(url, { credentials: 'same-origin' });
    if (!response.ok) {
      const data = await response.json().catch(() => null);
      throw new Error(errorMessage(data, response.status));
    }
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement('a');
    anchor.href = url;
    anchor.download = fileName || '';
    anchor.style.display = 'none';
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    URL.revokeObjectURL(url);
  } catch (error) {
    if (error?.name === 'AbortError') throw cancelledError();
    throw error;
  }
}

async function createServerDownload(payload, signal) {
  const response = await fetch(`${BASE_URL}/downloads`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
    signal,
  });
  return parseResponse(response);
}

async function httpDownload(payload, onProgress, signal) {
  const saveLocation = canSaveToDisk() ? await requestSaveLocation(payload) : null;
  onProgress?.(5);

  // The server downloads and prepares the file, then returns a short-lived URL.
  let created;
  try {
    created = await createServerDownload(payload, signal);
  } catch (error) {
    if (signal?.aborted || error?.name === 'AbortError') throw cancelledError();
    throw error;
  }
  const downloadUrl = new URL(created.downloadUrl, `${BASE_URL}/`).toString();
  const fileName = created.fileName || suggestedFileName(payload);

  if (saveLocation) {
    let response;
    try {
      response = await fetch(downloadUrl, { signal });
    } catch (error) {
      if (signal?.aborted || error?.name === 'AbortError') throw cancelledError();
      throw error;
    }
    if (!response.ok) {
      const data = await response.json().catch(() => null);
      throw new Error(errorMessage(data, response.status));
    }
    await writeResponseToDisk(saveLocation.handle, response, onProgress, signal);
  } else {
    // Native browser download: fetch the file and trigger a download.
    // Try Blob URL first (modern browsers), then fallback to anchor click
    // for environments without Blob support, without navigating the page.
    try {
      const response = await fetch(downloadUrl, { signal });
      if (!response.ok) {
        // Try to parse as JSON error message
        const data = await response.json().catch(() => null);
        throw new Error(errorMessage(data, response.status));
      }
      // Try to get a Blob from the response
      let blob;
      try {
        blob = await response.blob();
      } catch (e) {
        blob = null;
      }
      if (blob && blob.size > 0) {
        const url = URL.createObjectURL(blob);
        const anchor = document.createElement('a');
        anchor.href = url;
        anchor.download = fileName || '';
        anchor.style.display = 'none';
        document.body.appendChild(anchor);
        anchor.click();
        anchor.remove();
        URL.revokeObjectURL(url);
      } else {
        // Blob not available; fallback to anchor click with the download URL.
        // This preserves backward compatibility without navigating to a raw API endpoint.
        const anchor = document.createElement('a');
        anchor.href = downloadUrl;
        anchor.download = fileName || '';
        anchor.style.display = 'none';
        document.body.appendChild(anchor);
        anchor.click();
        anchor.remove();
      }
    } catch (error) {
      if (signal?.aborted || error?.name === 'AbortError') throw cancelledError();
      throw error;
    }
  }

  onProgress?.(100);
  const sizeBytes = Number(created.sizeBytes || 0);

  return {
    id: `dl-${Date.now()}`,
    fileName,
    quality: payload.quality,
    size: sizeBytes ? formatBytes(sizeBytes) : payload.size || '—',
    fallbackUrl: downloadUrl,
    savedToDisk: Boolean(saveLocation),
  };
}

export async function getPlatformStatus({ signal } = {}) {
  if (USE_MOCK) {
    return {
      youtube: {
        mode: 'mock',
        metadataAvailable: true,
        downloadAvailable: true,
        embedSupported: false,
        status: 'available',
        message: 'Running in mock demo mode.',
      },
      instagram: {
        mode: 'mock',
        metadataAvailable: true,
        downloadAvailable: true,
        embedSupported: false,
        status: 'available',
        message: 'Running in mock demo mode.',
      },
    };
  }

  const response = await fetch(`${BASE_URL}/platforms/status`, { signal });
  const data = await parseResponse(response);
  return data?.platforms || {};
}

export async function getVideoInfo(url, { signal } = {}) {
  if (USE_MOCK) return fetchMockVideoInfo(url);

  const response = await fetch(`${BASE_URL}/videos/info?url=${encodeURIComponent(url)}`, { signal });
  const data = await parseResponse(response);
  return normalizeVideoInfo(data, url);
}

/**
 * @param {object} payload  { url, videoId, title, format, quality, size }
 * @param {(progress:number)=>void} onProgress
 * @param {{ signal?: AbortSignal }} options
 */
export async function downloadVideo(payload, onProgress, { signal } = {}) {
  if (USE_MOCK) return simulateDownload(payload, onProgress);
  return httpDownload(payload, onProgress, signal);
}

import { VIDEO_CATALOG } from '../data/mockData';
import { detectContentType, detectPlatform } from '../utils/url';

const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

function pickMockVideo(url) {
  const platform = detectPlatform(url);
  const type = detectContentType(url, platform);
  const value = url.toLowerCase();

  // Deterministic sample data, with a couple of realistic failure cases.
  if (value.includes('private') || value.includes('unavailable')) {
    throw new Error('This video is private or unavailable. Try a public link.');
  }

  if (platform === 'youtube') {
    return type === 'YouTube Shorts' ? VIDEO_CATALOG.youtube.short : VIDEO_CATALOG.youtube.long;
  }

  if (type === 'Instagram Reel') return VIDEO_CATALOG.instagram.reel;
  if (type === 'Instagram Post') return VIDEO_CATALOG.instagram.post;
  return VIDEO_CATALOG.instagram.video;
}

export async function fetchMockVideoInfo(url) {
  await wait(900);
  return { ...pickMockVideo(url), sourceUrl: url };
}

/**
 * Simulates a download with incremental progress.
 * Replace this with a real upload/download job when the API is ready.
 */
export function simulateDownload({ url, videoId, title, format, quality, size }, onProgress) {
  return new Promise((resolve, reject) => {
    let progress = 0;
    const interval = setInterval(() => {
      try {
        progress = Math.min(100, progress + Math.round(7 + Math.random() * 16));
        onProgress?.(progress);

        if (progress >= 100) {
          clearInterval(interval);
          if ((url || '').toLowerCase().includes('unavailable')) {
            reject(new Error('The download could not be completed. Please try again.'));
            return;
          }
          const safeName = (title || videoId || 'downly-video')
            .replace(/[^\w\s-]/g, '')
            .trim()
            .slice(0, 48);
          resolve({
            id: `dl-${Date.now()}`,
            fileName: `${safeName}.${format}`,
            quality,
            size: size || '—',
          });
        }
      } catch (error) {
        clearInterval(interval);
        reject(error);
      }
    }, 180);
  });
}

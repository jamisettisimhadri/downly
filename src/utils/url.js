/**
 * URL helpers shared by the hero form, preview and history screens.
 * Keeping detection here makes it trivial to add more platforms later.
 */

export const PLATFORM = {
  INSTAGRAM: 'instagram',
  YOUTUBE: 'youtube',
};

const YOUTUBE_HOSTS = ['youtube.com', 'www.youtube.com', 'm.youtube.com', 'youtu.be', 'www.youtu.be'];
const INSTAGRAM_HOSTS = ['instagram.com', 'www.instagram.com', 'm.instagram.com'];

export function normalizeUrl(rawValue) {
  const value = rawValue.trim();
  if (!value) return '';
  if (/^[a-zA-Z][a-zA-Z0-9+.-]*:\/\//.test(value)) return value;
  return `https://${value}`;
}

function getHostname(url) {
  try {
    return new URL(normalizeUrl(url)).hostname.toLowerCase();
  } catch {
    return null;
  }
}

export function detectPlatform(url) {
  const host = getHostname(url);
  if (!host) return null;
  if (YOUTUBE_HOSTS.includes(host)) return PLATFORM.YOUTUBE;
  if (INSTAGRAM_HOSTS.includes(host)) return PLATFORM.INSTAGRAM;
  return null;
}

export function detectContentType(url, platform) {
  const value = normalizeUrl(url).toLowerCase();
  if (platform === PLATFORM.YOUTUBE) {
    if (value.includes('/shorts/')) return 'YouTube Shorts';
    return 'YouTube Video';
  }
  if (value.includes('/reel/') || value.includes('/reels/')) return 'Instagram Reel';
  if (value.includes('/tv/')) return 'Instagram Video';
  if (value.includes('/p/')) return 'Instagram Post';
  return 'Instagram Video';
}

/**
 * @returns {{ valid: boolean, platform: string|null, error: string, url: string }}
 */
export function validateUrl(rawValue) {
  const url = normalizeUrl(rawValue);

  if (!url || url === 'https://') {
    return { valid: false, platform: null, error: 'Paste an Instagram or YouTube link to continue.', url };
  }

  let parsed;
  try {
    parsed = new URL(url);
  } catch {
    return { valid: false, platform: null, error: 'That link looks incomplete. Check it and try again.', url };
  }

  if (!['http:', 'https:'].includes(parsed.protocol)) {
    return { valid: false, platform: null, error: 'Only http and https links are supported.', url };
  }

  if (/:\/\/[^/?#]*@/.test(url) || parsed.username || parsed.password) {
    return {
      valid: false,
      platform: null,
      error: 'Links with embedded credentials are not allowed.',
      url,
    };
  }

  if (parsed.port && !['80', '443'].includes(parsed.port)) {
    return { valid: false, platform: null, error: 'Use a standard http or https link.', url };
  }

  const platform = detectPlatform(url);
  if (!platform) {
    return {
      valid: false,
      platform: null,
      error: 'Unsupported link. Use an Instagram or YouTube video URL.',
      url,
    };
  }

  const path = parsed.pathname.replace(/\/+$/, '');
  const host = parsed.hostname.toLowerCase();
  const idPattern = /^[A-Za-z0-9_-]{3,128}$/;
  let hasId = false;
  if (platform === PLATFORM.YOUTUBE) {
    hasId =
      (path === '/watch' && idPattern.test(parsed.searchParams.get('v') || '')) ||
      (path === '/playlist' && idPattern.test(parsed.searchParams.get('list') || '')) ||
      /^\/(shorts|embed|live)\/[A-Za-z0-9_-]{3,128}$/.test(path) ||
      (['youtu.be', 'www.youtu.be'].includes(host) && idPattern.test(path.slice(1)));
  } else {
    hasId = /^\/(reel|reels|p|tv)\/[A-Za-z0-9_-]{3,128}$/.test(path);
  }

  if (!hasId) {
    return { valid: false, platform, error: 'We could not find a video in that link.', url };
  }

  return { valid: true, platform, error: '', url };
}

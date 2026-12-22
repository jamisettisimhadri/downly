import { describe, expect, it } from 'vitest';
import { detectContentType, detectPlatform, validateUrl } from '../utils/url';

describe('URL validation and platform detection', () => {
  it.each([
    ['https://www.youtube.com/watch?v=dQw4w9WgXcQ', 'youtube', 'YouTube Video'],
    ['https://youtube.com/shorts/akulY8r3Fmc', 'youtube', 'YouTube Shorts'],
    ['https://www.youtube.com/shorts/akulY8r3Fmc', 'youtube', 'YouTube Shorts'],
    ['https://youtu.be/dQw4w9WgXcQ', 'youtube', 'YouTube Video'],
    ['https://www.instagram.com/reel/C7xQ2vTgHkA/', 'instagram', 'Instagram Reel'],
    ['https://www.instagram.com/p/PHOTO123/', 'instagram', 'Instagram Post'],
    ['https://instagram.com/tv/VIDEO123/', 'instagram', 'Instagram Video'],
  ])('accepts %s', (url, platform, type) => {
    const result = validateUrl(url);
    expect(result.valid).toBe(true);
    expect(result.platform).toBe(platform);
    expect(detectPlatform(url)).toBe(platform);
    expect(detectContentType(url, platform)).toBe(type);
  });

  it.each([
    ['https://evil-youtube.com/watch?v=abc123', /Unsupported link/],
    ['https://youtube.com.evil.example/watch?v=abc123', /Unsupported link/],
    ['https://youtube.com@evil.example/watch?v=abc123', /credentials/],
    ['https://user:pass@youtube.com/watch?v=abc123', /credentials/],
    ['ftp://youtube.com/watch?v=abc123', /http and https/],
    ['https://youtube.com:8080/watch?v=abc123', /standard http or https/],
    ['https://youtube.com/', /could not find a video/],
    ['https://www.youtube.com/watch', /could not find a video/],
    ['https://www.instagram.com/', /could not find a video/],
    ['https://www.instagram.com/p/abc/def/', /could not find a video/],
    ['https://www.instagram.com/p/bad$id/', /could not find a video/],
  ])('rejects %s', (url, message) => {
    const result = validateUrl(url);
    expect(result.valid).toBe(false);
    expect(result.error).toMatch(message);
  });
});

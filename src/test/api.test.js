import { afterEach, describe, expect, it, vi } from 'vitest';
import { downloadVideo, getVideoInfo } from '../services/api';

const VIDEO_URL = 'https://www.instagram.com/p/PHOTO1/';
const YOUTUBE_URL = 'https://www.youtube.com/watch?v=abc123';

function jsonResponse(data, ok = true, status = 200) {
  return {
    ok,
    status,
    json: async () => data,
    headers: new Headers(),
  };
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('api service contract', () => {
  it('preserves an explicitly empty formats array for image-only posts', async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({
      platform: 'instagram',
      type: 'Instagram Post',
      title: 'Just a photo',
      formats: [],
      qualities: [],
      audioBitrates: [],
    }));
    vi.stubGlobal('fetch', fetchMock);

    const result = await getVideoInfo(VIDEO_URL);

    expect(result.formats).toEqual([]);
    expect(result.qualities).toEqual([]);
    expect(result.audioBitrates).toEqual([]);
  });

  it('normalizes supported video formats', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(jsonResponse({
      platform: 'youtube',
      formats: ['mp4', 'mp3'],
      qualities: [{ label: '720p', size: '—', note: 'HD' }],
      audioBitrates: [{ label: '192 kbps', size: '—', note: 'Audio' }],
    })));

    const result = await getVideoInfo(YOUTUBE_URL);

    expect(result.formats).toEqual(['mp4', 'mp3']);
    expect(result.qualities[0].label).toBe('720p');
  });

  it('uses a short-lived token URL and does not create a Blob', async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({
      downloadId: 'tok-123',
      fileName: 'clip.mp4',
      sizeBytes: 1024,
      downloadUrl: '/api/downloads/tok-123',
    }));
    vi.stubGlobal('fetch', fetchMock);

    delete window.showSaveFilePicker;
    let clickedAnchor = null;
    const clickSpy = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function () {
      clickedAnchor = this;
    });
    const blobSpy = vi.spyOn(globalThis, 'Blob');

    const result = await downloadVideo(
      { url: YOUTUBE_URL, title: 'Clip', format: 'mp4', quality: '720p' },
      vi.fn(),
    );

    // 2 fetches: POST /api/downloads (creates token) + GET /api/downloads/{id} (fetches file)
// 1st fetch: create download token
expect(fetchMock).toHaveBeenCalledTimes(2);
    // 1st call: POST to create token
expect(fetchMock.mock.calls[0][0]).toMatch(/\/downloads$/);
    // 2nd call: GET the file for download (replaces openDirectDownload anchor navigation)
expect(fetchMock.mock.calls[1][0]).toMatch(/\/downloads\//);
    // fallbackUrl contains the token URL from the server response
expect(result.fallbackUrl).toContain('/api/downloads/tok-123');
    expect(result.size).toBe('1 KB');
    expect(blobSpy).not.toHaveBeenCalled();
    expect(clickSpy).toHaveBeenCalled();
    expect(clickedAnchor.href).toContain('/api/downloads/tok-123');
  });

  it('streams directly to a File System Access handle when available', async () => {
    const written = [];
    const handle = {
      createWritable: async () => ({
        write: async (chunk) => written.push(chunk),
        close: async () => {},
        abort: async () => {},
      }),
    };
    const showSaveFilePicker = vi.fn().mockResolvedValue(handle);
    vi.stubGlobal('showSaveFilePicker', showSaveFilePicker);
    vi.stubGlobal('fetch', vi.fn()
      .mockResolvedValueOnce(jsonResponse({
        downloadId: 'tok-456',
        fileName: 'clip.mp4',
        sizeBytes: 8,
        downloadUrl: '/api/downloads/tok-456',
      }))
      .mockResolvedValueOnce({
        ok: true,
        headers: new Headers({ 'content-length': '8' }),
        body: {
          getReader: () => {
            let done = false;
            return {
              read: async () => {
                if (done) return { done: true };
                done = true;
                return { done: false, value: new Uint8Array([1, 2, 3, 4, 5, 6, 7, 8]) };
              },
            };
          },
        },
      }));

    const progress = [];
    const result = await downloadVideo(
      { url: YOUTUBE_URL, title: 'Clip', format: 'mp4', quality: '720p' },
      (value) => progress.push(value),
    );

    expect(showSaveFilePicker).toHaveBeenCalled();
    expect(written).toHaveLength(1);
    expect(result.savedToDisk).toBe(true);
    expect(progress.at(-1)).toBe(100);
  });

  it('surfaces backend error messages safely', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(
      jsonResponse({ detail: 'YouTube blocked this request.' }, false, 502),
    ));

    await expect(getVideoInfo(YOUTUBE_URL)).rejects.toThrow('YouTube blocked this request.');
  });

  it('normalizes Instagram carousel mediaItems and YouTube Shorts metadata', async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(jsonResponse({
        platform: 'instagram',
        type: 'Instagram Carousel',
        title: 'Slides',
        formats: ['jpg', 'mp4', 'mp3'],
        isCarousel: true,
        mediaItems: [
          { index: 0, kind: 'image', formats: ['jpg'], thumbnail: 'https://example.com/a.jpg' },
          { index: 1, kind: 'video', formats: ['mp4', 'mp3'], qualities: [{ label: 'Original', size: '—' }] },
        ],
      }))
      .mockResolvedValueOnce(jsonResponse({
        platform: 'youtube',
        type: 'YouTube Shorts',
        title: 'Short clip',
        formats: ['mp4', 'mp3'],
        duration: '0:42',
        qualities: [{ label: '720p', size: '—' }],
      }));
    vi.stubGlobal('fetch', fetchMock);

    const carousel = await getVideoInfo('https://www.instagram.com/p/CAR123/');
    expect(carousel.isCarousel).toBe(true);
    expect(carousel.mediaItems).toHaveLength(2);
    expect(carousel.mediaItems[0].formats).toEqual(['jpg']);
    expect(carousel.mediaItems[1].formats).toEqual(['mp4', 'mp3']);

    const short = await getVideoInfo('https://www.youtube.com/shorts/abc123');
    expect(short.type).toBe('YouTube Shorts');
    expect(short.duration).toBe('0:42');
    expect(short.qualities[0].label).toBe('720p');
  });

  it('sends format jpg and mediaIndex for carousel image downloads', async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({
      downloadId: 'tok-789',
      fileName: 'slides_2.jpg',
      sizeBytes: 2048,
      downloadUrl: '/api/downloads/tok-789',
    }));
    vi.stubGlobal('fetch', fetchMock);
    delete window.showSaveFilePicker;
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});

    await downloadVideo(
      {
        url: 'https://www.instagram.com/p/CAR123/',
        title: 'Slides',
        format: 'jpg',
        quality: 'Original',
        mediaIndex: 1,
      },
      vi.fn(),
    );

    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toMatchObject({
      format: 'jpg',
      mediaIndex: 1,
    });
    expect(fetchMock.mock.calls[0][1].body).not.toContain('videoId');
  });

  it('passes an AbortSignal to fetch and maps cancellation to DownloadCancelledError', async () => {
    const abortError = new Error('The operation was aborted');
    abortError.name = 'AbortError';
    const fetchMock = vi.fn().mockRejectedValue(abortError);
    vi.stubGlobal('fetch', fetchMock);
    delete window.showSaveFilePicker;
    const controller = new AbortController();

    await expect(downloadVideo(
      { url: YOUTUBE_URL, title: 'Clip', format: 'mp4', quality: '720p' },
      vi.fn(),
      { signal: controller.signal },
    )).rejects.toMatchObject({ name: 'DownloadCancelledError', message: 'Download cancelled.' });

    expect(fetchMock.mock.calls[0][1].signal).toBe(controller.signal);
  });
});

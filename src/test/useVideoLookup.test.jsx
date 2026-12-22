import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, renderHook, waitFor } from '@testing-library/react';
import { useVideoLookup } from '../hooks/useVideoLookup';
import { getVideoInfo } from '../services/api';

vi.mock('../services/api', () => ({
  getVideoInfo: vi.fn(),
}));

const URL_ONE = 'https://www.youtube.com/watch?v=firstvideo';
const URL_TWO = 'https://www.youtube.com/watch?v=secondvideo';

function makeVideo(id) {
  return {
    id,
    title: `Video ${id}`,
    platform: 'youtube',
    platformLabel: 'YouTube',
    type: 'YouTube Video',
    thumbnail: 'https://example.com/thumb.jpg',
    duration: '1:00',
    views: '10 views',
    published: 'Jan 2025',
    sourceUrl: id,
    formats: ['mp4', 'mp3'],
    qualities: [{ label: '720p', size: '—', note: 'HD' }],
    audioBitrates: [{ label: '192 kbps', size: '—', note: 'Audio' }],
  };
}

function deferred() {
  let resolve;
  let reject;
  const promise = new Promise((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

describe('useVideoLookup', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('ignores an outdated response when overlapping lookups resolve out of order', async () => {
    const first = deferred();
    const second = deferred();
    getVideoInfo
      .mockImplementationOnce(() => first.promise)
      .mockImplementationOnce(() => second.promise);

    const { result } = renderHook(() => useVideoLookup());

    let firstLookup;
    let secondLookup;
    await act(async () => {
      firstLookup = result.current.lookup(URL_ONE);
      secondLookup = result.current.lookup(URL_TWO);
    });

    expect(getVideoInfo).toHaveBeenCalledTimes(2);
    expect(getVideoInfo.mock.calls[0][1].signal.aborted).toBe(true);

    await act(async () => {
      second.resolve(makeVideo(URL_TWO));
    });
    await waitFor(() => expect(result.current.status).toBe('ready'));
    expect(result.current.video.title).toBe('Video https://www.youtube.com/watch?v=secondvideo');

    await act(async () => {
      first.resolve(makeVideo(URL_ONE));
      await Promise.all([firstLookup, secondLookup]);
    });

    expect(result.current.video.title).toBe('Video https://www.youtube.com/watch?v=secondvideo');
    expect(result.current.selectedOption.label).toBe('720p');
  });

  it('clears preview and format when the request is aborted by a new lookup', async () => {
    const first = deferred();
    getVideoInfo
      .mockImplementationOnce(() => first.promise)
      .mockImplementationOnce(async () => makeVideo(URL_TWO));

    const { result } = renderHook(() => useVideoLookup());

    await act(async () => {
      result.current.lookup(URL_ONE);
    });
    await act(async () => {
      await result.current.lookup(URL_TWO);
    });

    expect(result.current.status).toBe('ready');
    await act(async () => {
      first.reject(new Error('Aborted'));
    });
    expect(result.current.status).toBe('ready');
    expect(result.current.video.title).toContain('secondvideo');
  });

  it('aborts in-flight requests on unmount', async () => {
    const request = deferred();
    getVideoInfo.mockImplementationOnce(() => request.promise);

    const { result, unmount } = renderHook(() => useVideoLookup());
    await act(async () => {
      result.current.lookup(URL_ONE);
    });

    const signal = getVideoInfo.mock.calls[0][1].signal;
    unmount();
    expect(signal.aborted).toBe(true);
  });

  it('shows validation errors and clears previous video', async () => {
    const { result } = renderHook(() => useVideoLookup());

    await act(async () => {
      expect(await result.current.lookup(URL_ONE)).toBe(false);
    });
    expect(result.current.status).toBe('error');
    expect(result.current.video).toBeNull();

    await act(async () => {
      expect(await result.current.lookup('https://evil.example/video')).toBe(false);
    });
    expect(result.current.error).toMatch(/Unsupported link/);
    expect(result.current.video).toBeNull();
  });

  it('handles image-only posts with jpg format only', async () => {
    getVideoInfo.mockResolvedValueOnce({
      ...makeVideo('PHOTO'),
      platform: 'instagram',
      platformLabel: 'Instagram',
      type: 'Instagram Post',
      formats: ['jpg'],
      qualities: [],
      audioBitrates: [],
    });

    const { result } = renderHook(() => useVideoLookup());
    await act(async () => {
      await result.current.lookup('https://www.instagram.com/p/PHOTO/');
    });

    expect(result.current.status).toBe('ready');
    expect(result.current.video.formats).toEqual(['jpg']);
    expect(result.current.format).toBe('jpg');
    expect(result.current.selectedOption.label).toBe('Original');
  });

  it('selects default download option per carousel item', async () => {
    getVideoInfo.mockResolvedValueOnce({
      ...makeVideo('CAROUSEL'),
      platform: 'instagram',
      platformLabel: 'Instagram',
      type: 'Instagram Carousel',
      formats: ['jpg', 'mp4', 'mp3'],
      isCarousel: true,
      mediaItems: [
        { index: 0, kind: 'image', formats: ['jpg'], qualities: [], audioBitrates: [] },
        { index: 1, kind: 'image', formats: ['jpg'], qualities: [], audioBitrates: [] },
        {
          index: 2,
          kind: 'video',
          formats: ['mp4', 'mp3'],
          qualities: [{ label: 'Original', size: '—', note: 'Source quality' }],
          audioBitrates: [{ label: '192 kbps', size: '—', note: 'High' }],
        },
      ],
    });

    const { result } = renderHook(() => useVideoLookup());
    await act(async () => {
      await result.current.lookup('https://www.instagram.com/p/CAROUSEL/');
    });

    expect(result.current.selectedItemIndex).toBe(0);
    expect(result.current.format).toBe('jpg');
    await act(async () => {
      result.current.selectItem(2);
    });
    expect(result.current.selectedItemIndex).toBe(2);
    expect(result.current.format).toBe('mp4');
    expect(result.current.selectedOption.label).toBe('Original');
  });
});

import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import HomePage from '../pages/HomePage';
import { downloadVideo, getPlatformStatus, getVideoInfo } from '../services/api';
import { ThemeProvider } from '../context/ThemeContext';
import { HistoryProvider } from '../context/HistoryContext';
import { ToastProvider } from '../context/ToastContext';

vi.mock('../services/api', () => ({
  getVideoInfo: vi.fn(),
  downloadVideo: vi.fn(),
  getPlatformStatus: vi.fn().mockResolvedValue({
    youtube: { status: 'metadata_only', mode: 'embed', downloadAvailable: false, metadataAvailable: true },
    instagram: { status: 'available', mode: 'instaloader', downloadAvailable: true, metadataAvailable: true },
  }),
}));

const URL_ONE = 'https://www.youtube.com/watch?v=firstvideo';
const URL_TWO = 'https://www.youtube.com/watch?v=secondvideo';

const video = {
  id: 'abc',
  platform: 'youtube',
  platformLabel: 'YouTube',
  type: 'YouTube Video',
  title: 'Loaded video',
  author: 'Creator',
  duration: '2:05',
  views: '1.2K views',
  published: 'Jan 2025',
  thumbnail: 'https://example.com/thumb.jpg',
  sourceUrl: URL_ONE,
  formats: ['mp4', 'mp3'],
  qualities: [{ label: '720p', size: '—', note: 'HD' }],
  audioBitrates: [{ label: '192 kbps', size: '—', note: 'Audio' }],
};

function renderHomePage() {
  return render(
    <ThemeProvider>
      <HistoryProvider>
        <ToastProvider>
          <MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
            <HomePage />
          </MemoryRouter>
        </ToastProvider>
      </HistoryProvider>
    </ThemeProvider>,
  );
}

describe('HomePage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.useRealTimers();
    getPlatformStatus.mockResolvedValue({
      youtube: { status: 'metadata_only', mode: 'embed', downloadAvailable: false, metadataAvailable: true },
      instagram: { status: 'available', mode: 'instaloader', downloadAvailable: true, metadataAvailable: true },
    });
  });

  it('immediately clears the preview and selected format when the URL changes', async () => {
    getVideoInfo.mockResolvedValue(video);
    renderHomePage();

    const input = screen.getByLabelText('Video URL');
    await userEvent.type(input, URL_ONE);
    await userEvent.click(screen.getByRole('button', { name: /^download/i }));
    await waitFor(() => expect(screen.getByText('Loaded video')).toBeInTheDocument());
    expect(screen.getByRole('button', { name: /download now/i })).toBeEnabled();

    await userEvent.type(input, 'x');

    expect(screen.queryByText('Loaded video')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /download now/i })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /^download/i })).toBeEnabled();
  });

  it('shows loading state and handles download errors without fake success', async () => {
    getVideoInfo.mockResolvedValue(video);
    let rejectDownload;
    downloadVideo.mockImplementation(() => new Promise((_resolve, reject) => {
      rejectDownload = reject;
    }));
    renderHomePage();

    const input = screen.getByLabelText('Video URL');
    await userEvent.type(input, URL_ONE);
    await userEvent.click(screen.getByRole('button', { name: /^download/i }));
    await waitFor(() => expect(screen.getByText('Loaded video')).toBeInTheDocument());

    await userEvent.click(screen.getByRole('button', { name: /download now/i }));
    expect(screen.getByText('Preparing file...')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /preparing file/i })).toBeDisabled();

    rejectDownload(new Error('The YouTube download failed. Try again later.'));

    await waitFor(() => expect(screen.getByText('Download failed')).toBeInTheDocument());
    expect(screen.getByText('The YouTube download failed. Try again later.')).toBeInTheDocument();
    expect(JSON.parse(localStorage.getItem('downly-history'))[0].status).toBe('failed');
    expect(screen.getByRole('button', { name: /download now/i })).toBeEnabled();
  });

  it('renders a clear notice for an image-only Instagram post', async () => {
    getVideoInfo.mockResolvedValue({
      ...video,
      platform: 'instagram',
      platformLabel: 'Instagram',
      type: 'Instagram Post',
      formats: [],
      qualities: [],
      audioBitrates: [],
      sourceUrl: 'https://www.instagram.com/p/PHOTO1/',
    });
    renderHomePage();

    const input = screen.getByLabelText('Video URL');
    await userEvent.type(input, 'https://www.instagram.com/p/PHOTO1/');
    await userEvent.click(screen.getByRole('button', { name: /^download/i }));

    await waitFor(() => expect(screen.getByText(/does not contain downloadable video/i)).toBeInTheDocument());
    expect(screen.queryByRole('button', { name: /download now/i })).not.toBeInTheDocument();
  });

  it('cancels an in-flight download when Cancel download is clicked', async () => {
    getVideoInfo.mockResolvedValue(video);
    let signal;
    let rejectDownload;
    downloadVideo.mockImplementation((_payload, _onProgress, options) => {
      signal = options?.signal;
      return new Promise((_resolve, reject) => { rejectDownload = reject; });
    });
    renderHomePage();

    const input = screen.getByLabelText('Video URL');
    await userEvent.type(input, URL_ONE);
    await userEvent.click(screen.getByRole('button', { name: /^download/i }));
    await waitFor(() => expect(screen.getByText('Loaded video')).toBeInTheDocument());

    await userEvent.click(screen.getByRole('button', { name: /download now/i }));
    const cancelButton = await screen.findByRole('button', { name: /cancel download/i });
    expect(signal.aborted).toBe(false);

    await userEvent.click(cancelButton);
    expect(signal.aborted).toBe(true);
    const cancelled = new Error('Download cancelled.');
    cancelled.name = 'DownloadCancelledError';
    rejectDownload(cancelled);

    await waitFor(() => expect(screen.getByText('Download cancelled')).toBeInTheDocument());
    expect(screen.getByRole('button', { name: /download now/i })).toBeEnabled();
  });
});

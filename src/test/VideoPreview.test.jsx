import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import VideoPreview from '../components/VideoPreview';

const baseVideo = {
  id: 'abc',
  platform: 'youtube',
  platformLabel: 'YouTube',
  type: 'YouTube Video',
  title: 'Sample video',
  author: 'Creator',
  duration: '2:05',
  views: '1.2K views',
  published: 'Jan 2025',
  thumbnail: 'https://example.com/thumb.jpg',
  formats: ['mp4', 'mp3'],
  qualities: [{ label: '720p', size: '—', note: 'HD' }],
  audioBitrates: [{ label: '192 kbps', size: '—', note: 'Audio' }],
};

describe('VideoPreview', () => {
  it('shows a clear message and hides MP4/MP3 options for image-only posts', () => {
    render(
      <VideoPreview
        video={{ ...baseVideo, platform: 'instagram', platformLabel: 'Instagram', type: 'Instagram Post', formats: [], qualities: [], audioBitrates: [] }}
        format=""
        selectedOption={null}
        onFormatChange={vi.fn()}
        onOptionChange={vi.fn()}
        onDownload={vi.fn()}
        onReset={vi.fn()}
        isDownloading={false}
        progress={0}
      />,
    );

    expect(screen.getByText(/does not contain downloadable video/i)).toBeInTheDocument();
    expect(screen.queryByText('MP4 video')).not.toBeInTheDocument();
    expect(screen.queryByText('MP3 audio')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /download now/i })).not.toBeInTheDocument();
  });

  it('disables downloads and shows preparing state while downloading', async () => {
    const onDownload = vi.fn();
    render(
      <VideoPreview
        video={baseVideo}
        format="mp4"
        selectedOption={baseVideo.qualities[0]}
        onFormatChange={vi.fn()}
        onOptionChange={vi.fn()}
        onDownload={onDownload}
        onReset={vi.fn()}
        isDownloading
        progress={0}
      />,
    );

    expect(screen.getByText('Preparing file...')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /preparing file/i })).toBeDisabled();
    expect(screen.getByRole('button', { name: /mp3 audio/i })).toBeDisabled();
  });

  it('calls onDownload with the selected option', async () => {
    const onDownload = vi.fn();
    render(
      <VideoPreview
        video={baseVideo}
        format="mp4"
        selectedOption={baseVideo.qualities[0]}
        onFormatChange={vi.fn()}
        onOptionChange={vi.fn()}
        onDownload={onDownload}
        onReset={vi.fn()}
        isDownloading={false}
        progress={0}
      />,
    );

    await userEvent.click(screen.getByRole('button', { name: /download now/i }));

    expect(onDownload).toHaveBeenCalledWith(baseVideo.qualities[0]);
  });
});

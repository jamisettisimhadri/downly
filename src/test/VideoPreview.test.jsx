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

  it('shows only the JPG option for image-only posts and downloads as jpg', async () => {
    const onDownload = vi.fn();
    const imagePost = {
      ...baseVideo,
      platform: 'instagram',
      platformLabel: 'Instagram',
      type: 'Instagram Post',
      formats: ['jpg'],
      qualities: [],
      audioBitrates: [],
    };

    render(
      <VideoPreview
        video={imagePost}
        format="jpg"
        selectedOption={{ label: 'Original', size: '—', note: 'Image' }}
        onFormatChange={vi.fn()}
        onOptionChange={vi.fn()}
        onDownload={onDownload}
        onReset={vi.fn()}
        isDownloading={false}
        progress={0}
      />,
    );

    expect(screen.getByRole('button', { name: /jpg image/i })).toBeEnabled();
    expect(screen.queryByRole('button', { name: /mp4 video/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /mp3 audio/i })).not.toBeInTheDocument();
    expect(screen.queryByText('Video quality')).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: /download image/i }));
    expect(onDownload).toHaveBeenCalledWith(
      { label: 'Original', size: '—', note: 'Image' },
      { format: 'jpg', mediaIndex: null },
    );
  });

  it('renders each carousel item with its own format and download target', async () => {
    const onDownload = vi.fn();
    const carousel = {
      ...baseVideo,
      platform: 'instagram',
      platformLabel: 'Instagram',
      type: 'Instagram Carousel',
      formats: ['jpg', 'mp4', 'mp3'],
      isCarousel: true,
      mediaItems: [
        {
          index: 0,
          kind: 'image',
          title: '1 of 3',
          formats: ['jpg'],
          qualities: [],
          audioBitrates: [],
          thumbnail: 'https://example.com/1.jpg',
        },
        {
          index: 1,
          kind: 'image',
          title: '2 of 3',
          formats: ['jpg'],
          qualities: [],
          audioBitrates: [],
          thumbnail: 'https://example.com/2.jpg',
        },
        {
          index: 2,
          kind: 'video',
          title: '3 of 3',
          formats: ['mp4', 'mp3'],
          qualities: [{ label: 'Original', size: '—', note: 'Source quality' }],
          audioBitrates: [{ label: '192 kbps', size: '—', note: 'High' }],
          thumbnail: 'https://example.com/3.jpg',
        },
      ],
    };

    render(
      <VideoPreview
        video={carousel}
        format="jpg"
        selectedOption={{ label: 'Original', size: '—', note: 'Image' }}
        onFormatChange={vi.fn()}
        onOptionChange={vi.fn()}
        onDownload={onDownload}
        onReset={vi.fn()}
        isDownloading={false}
        progress={0}
      />,
    );

    expect(screen.getByText(/carousel · 3 media items/i)).toBeInTheDocument();
    const imageButtons = screen.getAllByRole('button', { name: /download image/i });
    expect(imageButtons).toHaveLength(2);

    await userEvent.click(imageButtons[1]);
    expect(onDownload).toHaveBeenCalledWith(
      { label: 'Original', size: '—', note: 'Image' },
      { format: 'jpg', mediaIndex: 1 },
    );

    const formatButtons = screen.getAllByRole('button', { name: 'MP3' });
    await userEvent.click(formatButtons[0]);
    await userEvent.click(screen.getByRole('button', { name: /^download$/i }));
    expect(onDownload).toHaveBeenLastCalledWith(
      { label: '192 kbps', size: '—', note: 'High' },
      { format: 'mp3', mediaIndex: 2 },
    );
  });

  it('displays YouTube Shorts title, duration and resolutions', () => {
    const short = {
      ...baseVideo,
      type: 'YouTube Shorts',
      title: 'Quick tip',
      duration: '0:35',
      formats: ['mp4', 'mp3'],
      qualities: [
        { label: '1080p', size: '—', note: 'Full HD' },
        { label: '720p', size: '—', note: 'HD' },
      ],
    };

    render(
      <VideoPreview
        video={short}
        format="mp4"
        selectedOption={short.qualities[0]}
        onFormatChange={vi.fn()}
        onOptionChange={vi.fn()}
        onDownload={vi.fn()}
        onReset={vi.fn()}
        isDownloading={false}
        progress={0}
      />,
    );

    expect(screen.getByText('YouTube Shorts')).toBeInTheDocument();
    expect(screen.getByText('Quick tip')).toBeInTheDocument();
    expect(screen.getByText(/0:35/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /1080p/i })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /720p/i })).toBeInTheDocument();
  });

  it('renders an embedded YouTube preview without crashing when embedUrl is provided', () => {
    const embedVideo = {
      ...baseVideo,
      embedUrl: 'https://www.youtube.com/embed/_LmQuAEe4OQ',
      watchUrl: 'https://www.youtube.com/watch?v=_LmQuAEe4OQ',
      formats: [],
      qualities: [],
      audioBitrates: [],
    };

    render(
      <VideoPreview
        video={embedVideo}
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

    expect(screen.getByText('YouTube video preview')).toBeInTheDocument();
    expect(screen.getByText('Preview only')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /download now/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /download image/i })).not.toBeInTheDocument();
    expect(screen.getByRole('link', { name: /^open youtube$/i })).toHaveAttribute(
      'href',
      'https://www.youtube.com/watch?v=_LmQuAEe4OQ',
    );
    expect(screen.getByRole('link', { name: /youtube studio/i })).toHaveAttribute(
      'href',
      'https://studio.youtube.com/',
    );
    expect(screen.getByRole('link', { name: /google takeout/i })).toHaveAttribute(
      'href',
      'https://takeout.google.com/',
    );
    expect(screen.getByTitle('Sample video')).toHaveAttribute(
      'src',
      'https://www.youtube.com/embed/_LmQuAEe4OQ',
    );
  });

  it('renders a vertical YouTube Shorts preview and hides download buttons', () => {
    const embedShort = {
      ...baseVideo,
      type: 'YouTube Shorts',
      title: 'Quick short',
      embedUrl: 'https://www.youtube.com/embed/J9OD_v3tduY',
      watchUrl: 'https://www.youtube.com/watch?v=J9OD_v3tduY',
      formats: [],
      qualities: [],
      audioBitrates: [],
    };

    const { container } = render(
      <VideoPreview
        video={embedShort}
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

    expect(screen.getByText('YouTube Shorts preview')).toBeInTheDocument();
    expect(screen.getByText('Preview only')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /download/i })).not.toBeInTheDocument();
    expect(container.querySelector('.preview-card__embed--shorts')).toBeInTheDocument();
  });

  it('labels downloadable Instagram media clearly', () => {
    render(
      <VideoPreview
        video={{ ...baseVideo, platform: 'instagram', platformLabel: 'Instagram', type: 'Instagram Reel' }}
        format="mp4"
        selectedOption={baseVideo.qualities[0]}
        onFormatChange={vi.fn()}
        onOptionChange={vi.fn()}
        onDownload={vi.fn()}
        onReset={vi.fn()}
        isDownloading={false}
        progress={0}
      />,
    );

    expect(screen.getByText('Downloadable')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /download now/i })).toBeEnabled();
  });
});

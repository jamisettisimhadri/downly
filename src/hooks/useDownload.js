import { useCallback, useRef, useState } from 'react';
import { downloadVideo } from '../services/api';
import { useToast } from '../context/ToastContext';

export function useDownload({ addEntry, updateEntry }) {
  const toast = useToast();
  const [isDownloading, setIsDownloading] = useState(false);
  const [progress, setProgress] = useState(0);
  const abortRef = useRef(null);

  const cancelDownload = useCallback(() => {
    abortRef.current?.abort();
  }, []);

  const startDownload = async (video, format, option, mediaIndex = null) => {
    if (!video || !option || isDownloading) return false;

    const item = mediaIndex !== null && Array.isArray(video.mediaItems)
      ? video.mediaItems[mediaIndex]
      : null;
    const title = item && video.mediaItems.length > 1
      ? `${video.title} (${mediaIndex + 1}/${video.mediaItems.length})`
      : video.title;

    const entry = {
      id: `dl-${Date.now()}`,
      title,
      sourceUrl: video.sourceUrl,
      platform: video.platform,
      platformLabel: video.platformLabel,
      type: video.type,
      thumbnail: video.thumbnail,
      date: Date.now(),
      status: 'downloading',
      format: format.toUpperCase(),
      quality: option.label,
      size: '—',
    };

    const controller = new AbortController();
    abortRef.current = controller;
    setIsDownloading(true);
    setProgress(0);
    addEntry(entry);

    try {
      const result = await downloadVideo(
        {
          url: video.sourceUrl,
          videoId: video.id,
          title: video.title,
          format,
          quality: option.label,
          size: option.size,
          ...(mediaIndex !== null ? { mediaIndex } : {}),
        },
        setProgress,
        { signal: controller.signal },
      );
      const savedToDisk = result.savedToDisk !== false;
      updateEntry(entry.id, { status: 'completed', size: result.size });
      toast.success(
        savedToDisk ? 'Download complete' : 'Download started',
        savedToDisk
          ? `${format.toUpperCase()} · ${option.label} saved to your chosen file.`
          : `${format.toUpperCase()} · ${option.label} opened in your browser. Use Save again if needed.`,
        result.fallbackUrl ? { label: 'Save again', href: result.fallbackUrl } : undefined,
      );
      return true;
    } catch (error) {
      updateEntry(entry.id, { status: 'failed' });
      if (error?.name === 'DownloadCancelledError' || error?.name === 'AbortError') {
        toast.info('Download cancelled', 'No file was saved.');
      } else {
        toast.error('Download failed', error.message || 'Please try again with another option.');
      }
      return false;
    } finally {
      if (abortRef.current === controller) abortRef.current = null;
      setIsDownloading(false);
      setProgress(0);
    }
  };

  return { isDownloading, progress, startDownload, cancelDownload };
}

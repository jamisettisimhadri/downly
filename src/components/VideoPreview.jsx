import { useEffect, useState } from 'react';
import {
  Check,
  Clock3,
  Download,
  Eye,
  FileAudio,
  FileImage,
  FileVideo,
  Layers,
  Loader2,
  Play,
  RotateCcw,
  UserRound,
} from 'lucide-react';
import PlatformBadge from './PlatformBadge';

const FORMATS = [
  { id: 'mp4', label: 'MP4 video', Icon: FileVideo },
  { id: 'mp3', label: 'MP3 audio', Icon: FileAudio },
  { id: 'jpg', label: 'JPG image', Icon: FileImage },
];
const IMAGE_OPTION = { label: 'Original', size: '—', note: 'Image' };

function defaultOption(item, nextFormat) {
  if (nextFormat === 'jpg') return IMAGE_OPTION;
  const options = nextFormat === 'mp3' ? item.audioBitrates : item.qualities;
  return (options || [])[0] || null;
}

function initialSelections(video) {
  const selections = {};
  (video.mediaItems || []).forEach((item) => {
    const nextFormat = (item.formats || []).includes('mp4') ? 'mp4' : (item.formats || [])[0] || '';
    selections[item.index] = { format: nextFormat, option: defaultOption(item, nextFormat) };
  });
  return selections;
}

export default function VideoPreview({
  video,
  format,
  selectedOption,
  onFormatChange,
  onOptionChange,
  onDownload,
  onReset,
  onCancel,
  isDownloading,
  progress,
}) {
  const [selections, setSelections] = useState(() => initialSelections(video));

  useEffect(() => {
    setSelections(initialSelections(video));
  }, [video]);

  const mediaItems = Array.isArray(video.mediaItems) ? video.mediaItems : [];
  const isCarousel = mediaItems.length > 1;
  const hasDownloadableVideo = Array.isArray(video.formats) && video.formats.length > 0;
  const videoHasEmbed = typeof video.embedUrl === 'string'
    && video.embedUrl.startsWith('https://www.youtube.com/embed/');
  const isImageOnly = hasDownloadableVideo && video.formats.length === 1 && video.formats[0] === 'jpg';
  const isVideoPreview = hasDownloadableVideo && (video.formats.includes('mp4') || video.formats.includes('mp3'));
  const isShort = video.type === 'YouTube Shorts';
  const options = format === 'mp3' ? video.audioBitrates || [] : video.qualities || [];
  const activeOption = format === 'jpg'
    ? IMAGE_OPTION
    : options.find((option) => option.label === selectedOption?.label) || options[0];
  const shownFormats = isImageOnly ? FORMATS.filter(({ id }) => id === 'jpg') : FORMATS;

  const updateItemFormat = (item, nextFormat) => {
    const option = defaultOption(item, nextFormat);
    setSelections((current) => ({
      ...current,
      [item.index]: { format: nextFormat, option },
    }));
  };

  const updateItemOption = (item, label) => {
    const selection = selections[item.index] || { format: item.formats[0] || '' };
    const itemOptions = selection.format === 'mp3'
      ? item.audioBitrates || []
      : selection.format === 'jpg'
        ? [IMAGE_OPTION]
        : item.qualities || [];
    setSelections((current) => ({
      ...current,
      [item.index]: {
        format: selection.format,
        option: itemOptions.find((entry) => entry.label === label) || itemOptions[0],
      },
    }));
  };

  return (
    <div className="preview-card" id="preview">
      <div className="preview-card__media">
        <img src={video.thumbnail} alt="" loading="lazy" />
        {isVideoPreview && <span className="preview-card__play" aria-hidden="true"><Play size={22} fill="currentColor" /></span>}
        {video.duration && video.duration !== '—' && (
          <span className="preview-card__duration"><Clock3 size={13} /> {video.duration}</span>
        )}
        <span className="preview-card__type">{video.type}</span>
      </div>

      <div className="preview-card__content">
        <div className="preview-card__topline">
          <div className="preview-card__topline-left">
            <PlatformBadge platform={video.platform} label={video.platformLabel} />
            {videoHasEmbed ? (
              <span className="availability-pill availability-pill--warning">
                <i aria-hidden="true" />
                Preview only
              </span>
            ) : hasDownloadableVideo ? (
              <span className="availability-pill availability-pill--success">
                <i aria-hidden="true" />
                Downloadable
              </span>
            ) : null}
          </div>
          <span className="preview-card__views"><Eye size={14} /> {video.views}</span>
        </div>

        <h3 className="preview-card__title">{video.title}</h3>
        <p className="preview-card__author">
          <UserRound size={14} /> {video.author} <span className="dot">·</span> {video.published}
        </p>

        <div className="preview-card__divider" />

        {videoHasEmbed ? (
          <div className="preview-card__notice" role="status">
            <strong>{isShort ? 'YouTube Shorts preview' : 'YouTube video preview'}</strong>
            <p>
              {video.availabilityNotice || (
                'YouTube previews show video details and the official player, not downloadable files. '
                + 'If you own this video, you can download your copy from YouTube Studio or Google Takeout.'
              )}
            </p>
            <div className="preview-card__notice-actions">
              <a className="button button--primary button--sm" href={video.watchUrl || video.embedUrl} target="_blank" rel="noreferrer">
                Open YouTube
              </a>
              <a className="button button--ghost button--sm" href="https://studio.youtube.com/" target="_blank" rel="noreferrer">
                Owner download (YouTube Studio)
              </a>
              <a className="button button--ghost button--sm" href="https://takeout.google.com/" target="_blank" rel="noreferrer">
                Google Takeout
              </a>
            </div>
            <div className={`preview-card__embed ${isShort ? 'preview-card__embed--shorts' : ''}`}>
              <iframe
                src={video.embedUrl}
                title={video.title || 'YouTube video'}
                loading="lazy"
                allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share"
                allowFullScreen
              />
            </div>
          </div>
        ) : !hasDownloadableVideo ? (
          <div className="preview-card__notice" role="status">
            <strong>This post does not contain downloadable video.</strong>
            <p>Image-only Instagram posts cannot be downloaded as MP4 or MP3. Try a Reel, video, or a post that includes video.</p>
          </div>
        ) : isCarousel ? (
          <>
            <div className="option-group__head">
              <span><Layers size={14} /> Carousel · {mediaItems.length} media items</span>
              <span className="option-group__hint">Download each item separately</span>
            </div>
            <div className="carousel-grid" role="list">
              {mediaItems.map((item) => {
                const selection = selections[item.index] || { format: (item.formats || [])[0] || '' };
                const itemSelection = { ...selection, option: selection.option || defaultOption(item, selection.format) };
                const itemOptions = itemSelection.format === 'mp3'
                  ? item.audioBitrates || []
                  : itemSelection.format === 'jpg'
                    ? [IMAGE_OPTION]
                    : item.qualities || [];
                const active = itemOptions.find((entry) => entry.label === itemSelection.option?.label)
                  || itemOptions[0];

                return (
                  <article className="carousel-item" key={item.index} role="listitem">
                    <div className="carousel-item__media">
                      <img src={item.thumbnail || video.thumbnail} alt={`${video.title} — item ${item.index + 1}`} loading="lazy" />
                      <span className="carousel-item__index">{item.index + 1} / {mediaItems.length}</span>
                      <span className="carousel-item__kind">{item.kind === 'image' ? 'Image' : 'Video'}</span>
                    </div>
                    <div className="carousel-item__body">
                      <div className="carousel-item__formats">
                        {(item.formats || []).map((itemFormat) => (
                          <button
                            key={itemFormat}
                            type="button"
                            className={`carousel-item__format ${itemSelection.format === itemFormat ? 'carousel-item__format--active' : ''}`}
                            onClick={() => updateItemFormat(item, itemFormat)}
                            disabled={isDownloading}
                          >
                            {itemFormat.toUpperCase()}
                          </button>
                        ))}
                      </div>
                      {itemOptions.length > 1 && (
                        <select
                          className="carousel-item__select"
                          aria-label={`Quality for item ${item.index + 1}`}
                          value={active?.label || ''}
                          onChange={(event) => updateItemOption(item, event.target.value)}
                          disabled={isDownloading}
                        >
                          {itemOptions.map((entry) => (
                            <option key={entry.label} value={entry.label}>{entry.label}</option>
                          ))}
                        </select>
                      )}
                      <button
                        type="button"
                        className="button button--primary button--sm carousel-item__download"
                        onClick={() => onDownload(active, { format: itemSelection.format, mediaIndex: item.index })}
                        disabled={isDownloading || !active}
                      >
                        {isDownloading ? (
                          <><Loader2 className="spin" size={15} /> Preparing...</>
                        ) : (
                          <><Download size={15} /> {itemSelection.format === 'jpg' ? 'Download image' : 'Download'}</>
                        )}
                      </button>
                    </div>
                  </article>
                );
              })}
            </div>
            {isDownloading && (
              <>
                <div className="progress-track" aria-label={`Download progress ${progress}%`}>
                  <span style={{ width: `${progress}%` }} />
                </div>
                <button
                  type="button"
                  className="link-button preview-card__reset"
                  onClick={onCancel}
                >
                  Cancel download
                </button>
              </>
            )}
          </>
        ) : (
          <>
            <div className="option-group">
              <div className="option-group__head">
                <span>Output format</span>
                <span className="option-group__hint">{isImageOnly ? 'Photo download' : 'MP3 where supported'}</span>
              </div>
              <div className={`format-options ${isImageOnly ? 'format-options--single' : ''} ${shownFormats.length === 3 ? 'format-options--three' : ''}`}>
                {shownFormats.map(({ id, label, Icon }) => {
                  const disabled = !video.formats.includes(id);
                  return (
                    <button
                      key={id}
                      type="button"
                      className={`format-option ${format === id ? 'format-option--active' : ''}`}
                      onClick={() => onFormatChange(id)}
                      disabled={disabled || isDownloading}
                      title={disabled ? 'Audio is not available for this video' : label}
                    >
                      <Icon size={18} />
                      {label}
                      {format === id && <Check size={15} className="format-option__check" />}
                    </button>
                  );
                })}
              </div>
            </div>

            {format !== 'jpg' && (
              <div className="option-group">
                <div className="option-group__head">
                  <span>{format === 'mp3' ? 'Audio quality' : 'Video quality'}</span>
                  <span className="option-group__hint">{activeOption?.note || 'Select one'}</span>
                </div>
                <div className="quality-options">
                  {options.map((option) => (
                    <button
                      key={option.label}
                      type="button"
                      className={`quality-option ${activeOption?.label === option.label ? 'quality-option--active' : ''}`}
                      onClick={() => onOptionChange(option)}
                      disabled={isDownloading}
                    >
                      <span>
                        <strong>{option.label}</strong>
                        <small>{option.size}</small>
                      </span>
                      {activeOption?.label === option.label && <Check size={15} />}
                    </button>
                  ))}
                </div>
              </div>
            )}

            <div className="preview-card__footer">
              <div className="preview-card__summary">
                <span>Your selection</span>
                <strong>{format.toUpperCase()} · {activeOption?.label || '—'}</strong>
                <small>{isImageOnly ? 'Original photo' : `≈ ${activeOption?.size || '—'} estimated`}</small>
              </div>
              <button
                type="button"
                className="button button--primary preview-card__download"
                onClick={() => (isImageOnly
                  ? onDownload(activeOption, { format: 'jpg', mediaIndex: null })
                  : onDownload(activeOption))}
                disabled={!activeOption || isDownloading}
              >
                {isDownloading ? (
                  <><Loader2 className="spin" size={18} /> {progress > 0 ? `Downloading ${progress}%` : 'Preparing file...'}</>
                ) : (
                  <><Download size={18} /> {isImageOnly ? 'Download image' : 'Download now'}</>
                )}
              </button>
            </div>

            {isDownloading && (
              <>
                <div className="progress-track" aria-label={`Download progress ${progress}%`}>
                  <span style={{ width: `${progress}%` }} />
                </div>
                <button
                  type="button"
                  className="link-button preview-card__reset"
                  onClick={onCancel}
                >
                  Cancel download
                </button>
              </>
            )}
          </>
        )}

        <button type="button" className="link-button preview-card__reset" onClick={onReset} disabled={isDownloading}>
          <RotateCcw size={14} /> Analyze another link
        </button>
      </div>
    </div>
  );
}

import {
  Check,
  Clock3,
  Download,
  Eye,
  FileAudio,
  FileVideo,
  Loader2,
  Play,
  RotateCcw,
  UserRound,
} from 'lucide-react';
import PlatformBadge from './PlatformBadge';

const FORMATS = [
  { id: 'mp4', label: 'MP4 video', Icon: FileVideo },
  { id: 'mp3', label: 'MP3 audio', Icon: FileAudio },
];

export default function VideoPreview({
  video,
  format,
  selectedOption,
  onFormatChange,
  onOptionChange,
  onDownload,
  onReset,
  isDownloading,
  progress,
}) {
  const hasDownloadableVideo = Array.isArray(video.formats) && video.formats.length > 0;
  const options = format === 'mp3' ? video.audioBitrates || [] : video.qualities || [];
  const activeOption = options.find((option) => option.label === selectedOption?.label) || options[0];

  return (
    <div className="preview-card" id="preview">
      <div className="preview-card__media">
        <img src={video.thumbnail} alt="" loading="lazy" />
        <span className="preview-card__play" aria-hidden="true"><Play size={22} fill="currentColor" /></span>
        <span className="preview-card__duration"><Clock3 size={13} /> {video.duration}</span>
        <span className="preview-card__type">{video.type}</span>
      </div>

      <div className="preview-card__content">
        <div className="preview-card__topline">
          <PlatformBadge platform={video.platform} label={video.platformLabel} />
          <span className="preview-card__views"><Eye size={14} /> {video.views}</span>
        </div>

        <h3 className="preview-card__title">{video.title}</h3>
        <p className="preview-card__author">
          <UserRound size={14} /> {video.author} <span className="dot">·</span> {video.published}
        </p>

        <div className="preview-card__divider" />

        {!hasDownloadableVideo ? (
          <div className="preview-card__notice" role="status">
            <strong>This post does not contain downloadable video.</strong>
            <p>Image-only Instagram posts cannot be downloaded as MP4 or MP3. Try a Reel, video, or a post that includes video.</p>
          </div>
        ) : (
          <>
            <div className="option-group">
              <div className="option-group__head">
                <span>Output format</span>
                <span className="option-group__hint">MP3 where supported</span>
              </div>
              <div className="format-options">
                {FORMATS.map(({ id, label, Icon }) => {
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

            <div className="preview-card__footer">
              <div className="preview-card__summary">
                <span>Your selection</span>
                <strong>{format.toUpperCase()} · {activeOption?.label || '—'}</strong>
                <small>≈ {activeOption?.size || '—'} estimated</small>
              </div>
              <button
                type="button"
                className="button button--primary preview-card__download"
                onClick={() => onDownload(activeOption)}
                disabled={!activeOption || isDownloading}
              >
                {isDownloading ? (
                  <><Loader2 className="spin" size={18} /> {progress > 0 ? `Downloading ${progress}%` : 'Preparing file...'}</>
                ) : (
                  <><Download size={18} /> Download now</>
                )}
              </button>
            </div>

            {isDownloading && (
              <div className="progress-track" aria-label={`Download progress ${progress}%`}>
                <span style={{ width: `${progress}%` }} />
              </div>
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

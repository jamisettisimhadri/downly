import { CheckCircle2, Clock3, Download, Loader2, Trash2, XCircle } from 'lucide-react';
import PlatformBadge from './PlatformBadge';
import { formatExactDate, formatRelativeDate } from '../utils/format';

const STATUS = {
  completed: { label: 'Completed', Icon: CheckCircle2, className: 'success' },
  downloading: { label: 'Downloading', Icon: Loader2, className: 'progress' },
  failed: { label: 'Failed', Icon: XCircle, className: 'danger' },
  queued: { label: 'Queued', Icon: Clock3, className: 'warning' },
};

export default function HistoryRow({ item, onRemove, onRetry }) {
  const status = STATUS[item.status] || STATUS.queued;
  const StatusIcon = status.Icon;

  return (
    <article className="history-row">
      <div className="history-row__thumbnail">
        <img src={item.thumbnail} alt="" loading="lazy" />
      </div>

      <div className="history-row__main">
        <h3 title={item.title}>{item.title}</h3>
        <div className="history-row__meta">
          <PlatformBadge platform={item.platform} label={item.platformLabel} small />
          <span className="dot">·</span>
          <span>{item.type}</span>
          <span className="dot">·</span>
          <span>{item.format} {item.quality}</span>
        </div>
      </div>

      <div className="history-row__date" title={formatExactDate(item.date)}>
        <Clock3 size={14} />
        {formatRelativeDate(item.date)}
      </div>

      <div className="history-row__status">
        <span className={`status-pill status-pill--${status.className}`}>
          <StatusIcon className={item.status === 'downloading' ? 'spin' : ''} size={14} />
          {status.label}
        </span>
        <small>{item.size !== '—' ? item.size : '—'}</small>
      </div>

      <div className="history-row__actions">
        <button
          type="button"
          className="icon-button"
          onClick={() => onRetry(item)}
          aria-label={`Download ${item.title} again`}
          title="Download again"
        >
          <Download size={17} />
        </button>
        <button
          type="button"
          className="icon-button icon-button--danger"
          onClick={() => onRemove(item.id)}
          aria-label={`Remove ${item.title} from history`}
          title="Remove from history"
        >
          <Trash2 size={17} />
        </button>
      </div>
    </article>
  );
}

import { Download, SearchX } from 'lucide-react';
import { Link } from 'react-router-dom';

export default function EmptyState({ filtered = false, onClear }) {
  const Icon = filtered ? SearchX : Download;
  return (
    <div className="empty-state">
      <span className="empty-state__icon"><Icon size={30} /></span>
      <h3>{filtered ? 'No matching downloads' : 'No downloads yet'}</h3>
      <p>
        {filtered
          ? 'Try a different search term or clear the filters to see your full history.'
          : 'Your saved videos will appear here with their format, quality and status.'}
      </p>
      {filtered ? (
        <button type="button" className="button button--ghost button--sm" onClick={onClear}>
          Clear filters
        </button>
      ) : (
        <Link className="button button--primary button--sm" to="/#downloader">
          Start a download
        </Link>
      )}
    </div>
  );
}

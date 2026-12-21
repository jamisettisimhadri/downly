import { useMemo, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { CheckCircle2, Clock3, Download, Search, Trash2, XCircle } from 'lucide-react';
import HistoryRow from '../components/HistoryRow';
import EmptyState from '../components/EmptyState';
import { useHistoryContext } from '../context/HistoryContext';
import { useToast } from '../context/ToastContext';

const FILTERS = [
  { key: 'all', label: 'All' },
  { key: 'instagram', label: 'Instagram' },
  { key: 'youtube', label: 'YouTube' },
];

const STATUS_FILTERS = [
  { key: 'all', label: 'Any status' },
  { key: 'completed', label: 'Completed' },
  { key: 'downloading', label: 'Downloading' },
  { key: 'failed', label: 'Failed' },
];

export default function HistoryPage() {
  const { history, removeEntry, clearHistory } = useHistoryContext();
  const [query, setQuery] = useState('');
  const [platformFilter, setPlatformFilter] = useState('all');
  const [statusFilter, setStatusFilter] = useState('all');
  const [confirmClear, setConfirmClear] = useState(false);
  const navigate = useNavigate();
  const toast = useToast();

  const filtered = useMemo(() => {
    const term = query.trim().toLowerCase();
    return history.filter((item) => {
      const matchesTerm = !term || item.title.toLowerCase().includes(term) || (item.author || '').toLowerCase().includes(term);
      const matchesPlatform = platformFilter === 'all' || item.platform === platformFilter;
      const matchesStatus = statusFilter === 'all' || item.status === statusFilter;
      return matchesTerm && matchesPlatform && matchesStatus;
    });
  }, [history, query, platformFilter, statusFilter]);

  const stats = useMemo(() => [
    { label: 'Total downloads', value: history.length, Icon: Download, tone: 'violet' },
    { label: 'Completed', value: history.filter((item) => item.status === 'completed').length, Icon: CheckCircle2, tone: 'green' },
    { label: 'In progress', value: history.filter((item) => item.status === 'downloading').length, Icon: Clock3, tone: 'blue' },
    { label: 'Failed', value: history.filter((item) => item.status === 'failed').length, Icon: XCircle, tone: 'red' },
  ], [history]);

  const clearFilters = () => {
    setQuery('');
    setPlatformFilter('all');
    setStatusFilter('all');
  };

  const handleRemove = (id) => {
    removeEntry(id);
    toast.info('Entry removed', 'The item was removed from your history.');
  };

  const handleClear = () => {
    if (!confirmClear) {
      setConfirmClear(true);
      return;
    }
    clearHistory();
    setConfirmClear(false);
    toast.info('History cleared', 'All saved entries were removed.');
  };

  const handleRetry = (item) => {
    if (item.sourceUrl) {
      navigate('/', { state: { url: item.sourceUrl } });
      return;
    }
    toast.info('Sample entry', 'Paste a public video link to try a real preview.');
    navigate('/#downloader');
  };

  const isFiltered = Boolean(query || platformFilter !== 'all' || statusFilter !== 'all');

  return (
    <main className="history-page">
      <section className="history-hero">
        <div className="container">
          <div className="breadcrumbs"><Link to="/">Home</Link> <span>/</span> Download history</div>
          <div className="history-hero__row">
            <div>
              <span className="eyebrow">Your library</span>
              <h1>Download history</h1>
              <p>Every video you’ve saved, together in one tidy place.</p>
            </div>
            <div className="history-hero__buttons">
              {confirmClear && (
                <button type="button" className="button button--danger button--sm" onClick={handleClear}>
                  Confirm clear
                </button>
              )}
              <button
                type="button"
                className="button button--ghost button--sm"
                onClick={confirmClear ? () => setConfirmClear(false) : handleClear}
                disabled={history.length === 0}
              >
                <Trash2 size={15} /> {confirmClear ? 'Cancel' : 'Clear history'}
              </button>
            </div>
          </div>

          <div className="stats-grid">
            {stats.map(({ label, value, Icon, tone }) => (
              <div className="stat-card" key={label}>
                <span className={`stat-card__icon stat-card__icon--${tone}`}><Icon size={19} /></span>
                <span className="stat-card__value">{String(value).padStart(2, '0')}</span>
                <span className="stat-card__label">{label}</span>
              </div>
            ))}
          </div>
        </div>
      </section>

      <section className="container history-content">
        <div className="history-toolbar">
          <label className="search-field">
            <Search size={17} />
            <input
              type="search"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder="Search your downloads..."
              aria-label="Search download history"
            />
          </label>
          <div className="filter-group" aria-label="Filter by platform">
            {FILTERS.map((filter) => (
              <button
                key={filter.key}
                type="button"
                className={`filter-chip ${platformFilter === filter.key ? 'filter-chip--active' : ''}`}
                onClick={() => setPlatformFilter(filter.key)}
              >
                {filter.label}
              </button>
            ))}
          </div>
          <select
            className="select-field"
            value={statusFilter}
            onChange={(event) => setStatusFilter(event.target.value)}
            aria-label="Filter by status"
          >
            {STATUS_FILTERS.map((filter) => (
              <option key={filter.key} value={filter.key}>{filter.label}</option>
            ))}
          </select>
        </div>

        <div className="history-list__header">
          <h2>All downloads <span>{filtered.length}</span></h2>
          <span className="history-list__note">Stored locally in this browser</span>
        </div>

        {filtered.length === 0 ? (
          <EmptyState filtered={isFiltered} onClear={clearFilters} />
        ) : (
          <div className="history-list">
            {filtered.map((item) => (
              <HistoryRow key={item.id} item={item} onRemove={handleRemove} onRetry={handleRetry} />
            ))}
          </div>
        )}
      </section>
    </main>
  );
}

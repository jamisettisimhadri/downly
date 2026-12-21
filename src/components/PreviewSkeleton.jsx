export default function PreviewSkeleton() {
  return (
    <div className="preview-card preview-card--skeleton" aria-busy="true" aria-label="Loading video preview">
      <div className="preview-card__media skeleton skeleton--media" />
      <div className="preview-card__content">
        <div className="skeleton skeleton--badge" />
        <div className="skeleton skeleton--title" />
        <div className="skeleton skeleton--title skeleton--title-short" />
        <div className="skeleton skeleton--line" />
        <div className="skeleton skeleton--block" />
        <div className="skeleton skeleton--line skeleton--line-short" />
      </div>
      <span className="sr-only">Fetching video details…</span>
    </div>
  );
}

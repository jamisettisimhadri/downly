import { Download } from 'lucide-react';
import { Link } from 'react-router-dom';

export default function Logo({ compact = false }) {
  return (
    <Link className="brand" to="/" aria-label="Downly home">
      <span className="brand__mark">
        <Download size={20} strokeWidth={2.6} />
      </span>
      {!compact && (
        <span className="brand__name">
          Downly<span className="brand__dot">.</span>
        </span>
      )}
    </Link>
  );
}

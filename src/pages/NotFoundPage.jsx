import { Link } from 'react-router-dom';
import { ArrowLeft, Compass } from 'lucide-react';

export default function NotFoundPage() {
  return (
    <div className="container not-found">
      <span className="empty-state__icon"><Compass size={30} /></span>
      <span className="eyebrow">404 · Page not found</span>
      <h1>Looks like this link took a detour.</h1>
      <p>The page you are looking for does not exist or has moved.</p>
      <Link className="button button--primary" to="/"><ArrowLeft size={17} /> Back to home</Link>
    </div>
  );
}

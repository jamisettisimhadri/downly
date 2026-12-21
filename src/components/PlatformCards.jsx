import { ArrowUpRight, Instagram, Youtube } from 'lucide-react';

const CARDS = [
  {
    key: 'instagram',
    name: 'Instagram',
    description: 'Reels, posts & videos',
    hint: 'instagram.com/reel/...',
    Icon: Instagram,
    sample: 'https://www.instagram.com/reel/C7xQ2vTgHkA/',
  },
  {
    key: 'youtube',
    name: 'YouTube',
    description: 'Videos & Shorts',
    hint: 'youtube.com/watch?v=...',
    Icon: Youtube,
    sample: 'https://www.youtube.com/watch?v=dQw4w9WgXcQ',
  },
];

export default function PlatformCards({ selected, onSelect }) {
  return (
    <div className="platform-cards">
      {CARDS.map(({ key, name, description, hint, Icon, sample }) => (
        <button
          key={key}
          type="button"
          className={`platform-card platform-card--${key} ${selected === key ? 'platform-card--selected' : ''}`}
          onClick={() => onSelect(key, sample)}
          aria-pressed={selected === key}
        >
          <span className="platform-card__icon"><Icon size={22} /></span>
          <span className="platform-card__text">
            <strong>{name}</strong>
            <span>{description}</span>
            <code>{hint}</code>
          </span>
          <ArrowUpRight className="platform-card__arrow" size={18} />
        </button>
      ))}
    </div>
  );
}

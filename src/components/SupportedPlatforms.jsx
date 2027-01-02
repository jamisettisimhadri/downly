import { ArrowUpRight, Clapperboard, Image as ImageIcon, Instagram, Youtube, Zap } from 'lucide-react';
import SectionHeading from './SectionHeading';
import { platformStatusBadge } from '../utils/availability';

const ICONS = {
  instagram: Instagram,
  image: ImageIcon,
  clapperboard: Clapperboard,
  youtube: Youtube,
  zap: Zap,
};

export default function SupportedPlatforms({ platforms, availability }) {
  return (
    <section className="section" id="platforms">
      <div className="container">
        <SectionHeading
          eyebrow="Supported platforms"
          title="Everything you want to save, in one place"
          description="Live availability status is reported by the API so you always know which platforms support downloads or official embeds."
        />

        <div className="supported-grid">
          {platforms.map((platform) => {
            const Icon = ICONS[platform.icon];
            const status = availability?.[platform.family];
            const badge = availability ? platformStatusBadge(status) : null;
            return (
              <article className={`supported-card supported-card--${platform.family}`} key={platform.key}>
                <span className="supported-card__icon"><Icon size={23} /></span>
                <h3>{platform.label}</h3>
                <p>{platform.family === 'instagram' ? 'Public Instagram content' : 'Public YouTube content'}</p>
                {badge && (
                  <span
                    className={`availability-pill availability-pill--${badge.tone} supported-card__status`}
                    title={badge.title}
                  >
                    <i aria-hidden="true" />
                    {badge.label}
                  </span>
                )}
                <ArrowUpRight className="supported-card__arrow" size={18} />
              </article>
            );
          })}
        </div>
      </div>
    </section>
  );
}

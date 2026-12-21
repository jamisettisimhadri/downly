import { ArrowUpRight, Clapperboard, Image as ImageIcon, Instagram, Youtube, Zap } from 'lucide-react';
import SectionHeading from './SectionHeading';

const ICONS = {
  instagram: Instagram,
  image: ImageIcon,
  clapperboard: Clapperboard,
  youtube: Youtube,
  zap: Zap,
};

export default function SupportedPlatforms({ platforms }) {
  return (
    <section className="section" id="platforms">
      <div className="container">
        <SectionHeading
          eyebrow="Supported platforms"
          title="Everything you want to save, in one place"
          description="From a quick reel to a full-length video, Downly handles the formats you actually use."
        />

        <div className="supported-grid">
          {platforms.map((platform) => {
            const Icon = ICONS[platform.icon];
            return (
              <article className={`supported-card supported-card--${platform.family}`} key={platform.key}>
                <span className="supported-card__icon"><Icon size={23} /></span>
                <h3>{platform.label}</h3>
                <p>{platform.family === 'instagram' ? 'Public Instagram content' : 'Public YouTube content'}</p>
                <ArrowUpRight className="supported-card__arrow" size={18} />
              </article>
            );
          })}
        </div>
      </div>
    </section>
  );
}

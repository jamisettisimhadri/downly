import { Film, History, Music2, ShieldCheck, SlidersHorizontal, Smartphone, Zap } from 'lucide-react';
import SectionHeading from './SectionHeading';

const FEATURES = [
  {
    Icon: Zap,
    title: 'Lightning fast',
    description: 'Links are analyzed in a moment so you can get to the good part immediately.',
  },
  {
    Icon: Film,
    title: 'Video & audio',
    description: 'Save MP4 video or extract MP3 audio when the source offers a separate track.',
  },
  {
    Icon: SlidersHorizontal,
    title: 'Quality control',
    description: 'Pick from 360p to 1080p, or choose an audio bitrate that fits your storage.',
  },
  {
    Icon: ShieldCheck,
    title: 'Privacy first',
    description: 'Your links and downloads stay in your browser. No account required.',
  },
  {
    Icon: History,
    title: 'History built in',
    description: 'Every download is listed with its status, format, size and save date.',
  },
  {
    Icon: Smartphone,
    title: 'Works everywhere',
    description: 'A responsive interface that feels at home on desktop, tablet and mobile.',
  },
];

export default function Features() {
  return (
    <section className="section" id="features">
      <div className="container">
        <SectionHeading
          eyebrow="Why Downly"
          title="A downloader that gets out of your way"
          description="Thoughtful details that make saving content feel effortless, every single time."
        />
        <div className="features-grid">
          {FEATURES.map(({ Icon, title, description }) => (
            <article className="feature-card" key={title}>
              <span className="feature-card__icon"><Icon size={21} /></span>
              <h3>{title}</h3>
              <p>{description}</p>
            </article>
          ))}
        </div>
      </div>
    </section>
  );
}

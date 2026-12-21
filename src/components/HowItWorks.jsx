import { Download, Link2, SlidersHorizontal } from 'lucide-react';
import SectionHeading from './SectionHeading';

const STEPS = [
  {
    number: '01',
    Icon: Link2,
    title: 'Paste your link',
    description: 'Copy the URL of the video you want and drop it into the downloader.',
  },
  {
    number: '02',
    Icon: SlidersHorizontal,
    title: 'Pick your format',
    description: 'Choose MP4 video or MP3 audio, then select the quality that fits your needs.',
  },
  {
    number: '03',
    Icon: Download,
    title: 'Hit download',
    description: 'Your file is prepared in seconds and added to your download history.',
  },
];

export default function HowItWorks() {
  return (
    <section className="section section--tinted" id="how-it-works">
      <div className="container">
        <SectionHeading
          eyebrow="How it works"
          title="Three steps from link to download"
          description="No installs, no complicated settings. Just the video you want, ready to save."
        />
        <div className="steps-grid">
          {STEPS.map(({ number, Icon, title, description }) => (
            <article className="step-card" key={number}>
              <span className="step-card__number">{number}</span>
              <span className="step-card__icon"><Icon size={24} /></span>
              <h3>{title}</h3>
              <p>{description}</p>
            </article>
          ))}
        </div>
      </div>
    </section>
  );
}

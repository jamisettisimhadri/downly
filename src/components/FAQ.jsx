import { ChevronDown } from 'lucide-react';
import SectionHeading from './SectionHeading';

const QUESTIONS = [
  {
    q: 'Do I need an account?',
    a: 'No. Paste a link, preview it and download. Your download history is stored locally in your browser.',
  },
  {
    q: 'Which formats can I choose?',
    a: 'MP4 video is available for every supported source. MP3 audio appears whenever the video has a separate audio track, along with a few bitrate options.',
  },
  {
    q: 'Is this free to use?',
    a: 'The interface is free and open to try. Sample previews in this demo use realistic mock data until a download service is connected.',
  },
  {
    q: 'Am I allowed to download any video?',
    a: 'Only save content you own or have clear permission to download. Respect the creator’s rights and the platform’s terms of service.',
  },
];

export default function FAQ() {
  return (
    <section className="section section--tinted" id="faq">
      <div className="container faq-layout">
        <SectionHeading
          align="left"
          eyebrow="FAQ"
          title="Good questions, quick answers"
          description="Everything you need to know before your first download."
        />
        <div className="faq-list">
          {QUESTIONS.map(({ q, a }, index) => (
            <details className="faq-item" key={q} open={index === 0}>
              <summary>
                {q}
                <ChevronDown size={18} />
              </summary>
              <p>{a}</p>
            </details>
          ))}
        </div>
      </div>
    </section>
  );
}

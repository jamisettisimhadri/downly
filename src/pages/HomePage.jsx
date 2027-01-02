import { useEffect, useRef, useState } from 'react';
import { Link, useLocation } from 'react-router-dom';
import {
  AlertCircle,
  ArrowRight,
  Check,
  CheckCircle2,
  Play,
  ShieldCheck,
  Sparkles,
  Zap,
} from 'lucide-react';
import UrlInput from '../components/UrlInput';
import PlatformCards from '../components/PlatformCards';
import PreviewSkeleton from '../components/PreviewSkeleton';
import VideoPreview from '../components/VideoPreview';
import SupportedPlatforms from '../components/SupportedPlatforms';
import Features from '../components/Features';
import HowItWorks from '../components/HowItWorks';
import FAQ from '../components/FAQ';
import { useVideoLookup } from '../hooks/useVideoLookup';
import { useDownload } from '../hooks/useDownload';
import { useHistoryContext } from '../context/HistoryContext';
import { detectPlatform } from '../utils/url';
import { getPlatformStatus } from '../services/api';
import { SUPPORTED_PLATFORMS } from '../data/mockData';

const SAMPLE_LINKS = [
  { label: 'YouTube video', url: 'https://www.youtube.com/watch?v=dQw4w9WgXcQ' },
  { label: 'Instagram reel', url: 'https://www.instagram.com/reel/DhFCLOOhIfE/' },
];

export default function HomePage() {
  const location = useLocation();
  const inputRef = useRef(null);
  const [selectedPlatform, setSelectedPlatform] = useState(null);
  const [availability, setAvailability] = useState(null);
  const {
    urlInput, setUrlInput, video, status, error, format, selectedOption,
    setSelectedOption, lookup, reset, clearPreview, changeFormat,
  } = useVideoLookup();
  const { addEntry, updateEntry } = useHistoryContext();
  const { isDownloading, progress, startDownload, cancelDownload } = useDownload({ addEntry, updateEntry });

  useEffect(() => {
    const controller = new AbortController();
    getPlatformStatus({ signal: controller.signal })
      .then((platforms) => {
        if (!controller.signal.aborted && platforms) {
          setAvailability(platforms);
        }
      })
      .catch(() => {
        if (!controller.signal.aborted) {
          setAvailability({
            youtube: { status: 'offline' },
            instagram: { status: 'offline' },
          });
        }
      });
    return () => controller.abort();
  }, []);

  useEffect(() => {
    if (location.state?.url) {
      setUrlInput(location.state.url);
      setSelectedPlatform(detectPlatform(location.state.url));
      lookup(location.state.url);
    }
    // Navigation state is consumed once on arrival.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [location.state]);

  const handleInputChange = (value) => {
    setUrlInput(value);
    setSelectedPlatform(detectPlatform(value));
    if (video || status === 'loading' || status === 'error') {
      clearPreview();
    }
  };

  const handlePlatformSelect = (platform, sampleUrl) => {
    setSelectedPlatform(platform);
    lookup(sampleUrl);
    setTimeout(() => document.getElementById('preview')?.scrollIntoView({ behavior: 'smooth', block: 'start' }), 1100);
  };

  const handleSample = (url) => {
    setSelectedPlatform(detectPlatform(url));
    lookup(url);
    setTimeout(() => document.getElementById('preview')?.scrollIntoView({ behavior: 'smooth', block: 'start' }), 1100);
  };

  const handleReset = () => {
    reset();
    setSelectedPlatform(null);
    inputRef.current?.focus();
  };

  return (
    <main>
      <section className="hero" id="downloader">
        <div className="hero__orb hero__orb--one" aria-hidden="true" />
        <div className="hero__orb hero__orb--two" aria-hidden="true" />
        <div className="hero__grid" aria-hidden="true" />

        <div className="container hero__inner">
          <div className="hero__copy">
            <span className="hero__badge"><Sparkles size={14} /> Instant previews · No sign-up needed</span>
            <h1>
              Download Videos<br />
              <span>Without Hassle.</span>
            </h1>
            <p className="hero__subtitle">
              Download your favorite Instagram and YouTube content in one place.
            </p>

            <div className="hero__assurances">
              <span><CheckCircle2 size={15} /> Free to try</span>
              <span><ShieldCheck size={15} /> History stays in your browser</span>
              <span><Zap size={15} /> Ready in seconds</span>
            </div>

            <UrlInput
              value={urlInput}
              onChange={handleInputChange}
              onSubmit={() => lookup()}
              error={error}
              loading={status === 'loading'}
              inputRef={inputRef}
            />

            <div className="hero__samples">
              <span>Or try a sample:</span>
              {SAMPLE_LINKS.map((sample) => (
                <button key={sample.url} type="button" onClick={() => handleSample(sample.url)}>
                  {sample.label} <ArrowRight size={13} />
                </button>
              ))}
            </div>
          </div>

          <div className="hero__aside">
            <div className="showcase">
              <div className="showcase__header">
                <span className="showcase__dots"><i /><i /><i /></span>
                <span className="showcase__address">downly.app / preview</span>
                <span className="showcase__live"><i /> Live preview</span>
              </div>

              <div className="showcase__body">
                <div className="showcase__thumbnail">
                  <img src="/thumbs/kyoto.svg" alt="Sample video thumbnail" />
                  <span className="showcase__play"><Play size={20} fill="currentColor" /></span>
                  <span className="showcase__duration">8:24</span>
                </div>
                <div className="showcase__info">
                  <span className="showcase__chip">YouTube Video</span>
                  <strong>Golden Hour in Kyoto</strong>
                  <span className="showcase__author">Wander Studies · 1.2M views</span>
                  <div className="showcase__bar"><span /></div>
                  <div className="showcase__footer">
                    <span>MP4 · 1080p</span>
                    <span className="showcase__done"><Check size={14} /> Ready</span>
                  </div>
                </div>
              </div>

              <div className="showcase__float showcase__float--top">
                <span className="showcase__float-icon"><Zap size={15} /></span>
                <span><strong>Lightning fast</strong><small>Analysis complete</small></span>
              </div>
              <div className="showcase__float showcase__float--bottom">
                <span className="showcase__float-icon showcase__float-icon--pink"><Check size={15} /></span>
                <span><strong>Download saved</strong><small>Added to history</small></span>
              </div>
            </div>

            <div className="hero__platform-label">Choose a platform to try a sample</div>
            <PlatformCards selected={selectedPlatform} onSelect={handlePlatformSelect} availability={availability} />
          </div>
        </div>
      </section>

      <section className="container preview-section">
        {status === 'loading' && (
          <>
            <div className="preview-section__heading">
              <span className="eyebrow"><span className="pulse-dot" /> Fetching video details</span>
              <h2>Preparing your preview</h2>
            </div>
            <PreviewSkeleton />
          </>
        )}

        {status === 'error' && (
          <div className="error-card" role="alert">
            <span className="error-card__icon"><AlertCircle size={22} /></span>
            <div>
              <h3>We couldn’t read that link</h3>
              <p>{error}</p>
              <span>Tip: use a public Instagram post, Reel or carousel, or a public YouTube video or Short.</span>
            </div>
            <button type="button" className="button button--ghost button--sm" onClick={() => inputRef.current?.focus()}>
              Edit link
            </button>
          </div>
        )}

        {status === 'ready' && video && (
          <>
            <div className="preview-section__heading">
              <span className="eyebrow"><CheckCircle2 size={14} /> Video found</span>
              <h2>Your video preview</h2>
            </div>
            <VideoPreview
              video={video}
              format={format}
              selectedOption={selectedOption}
              onFormatChange={changeFormat}
              onOptionChange={setSelectedOption}
              onDownload={(option, target) => startDownload(
                video,
                target?.format || format,
                option,
                target?.mediaIndex ?? null,
              )}
              onReset={handleReset}
              isDownloading={isDownloading}
              progress={progress}
              onCancel={cancelDownload}
            />
          </>
        )}
      </section>

      <SupportedPlatforms platforms={SUPPORTED_PLATFORMS} availability={availability} />
      <Features />
      <HowItWorks />
      <FAQ />

      <section className="section section--cta">
        <div className="container">
          <div className="cta-card">
            <div className="cta-card__glow" aria-hidden="true" />
            <div>
              <span className="eyebrow eyebrow--light">Ready when you are</span>
              <h2>Save your next video in seconds.</h2>
              <p>Paste a link, choose your format and let Downly take care of the rest.</p>
            </div>
            <Link className="button button--light" to="/#downloader">
              Start downloading <ArrowRight size={18} />
            </Link>
          </div>
        </div>
      </section>
    </main>
  );
}

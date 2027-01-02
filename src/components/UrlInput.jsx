import { AlertCircle, ArrowRight, ClipboardPaste, Link2 } from 'lucide-react';
import { useToast } from '../context/ToastContext';
import Spinner from './Spinner';

export default function UrlInput({ value, onChange, onSubmit, error, loading, inputRef }) {
  const toast = useToast();

  const handlePaste = async () => {
    try {
      const text = await navigator.clipboard.readText();
      if (!text.trim()) {
        toast.error('Clipboard is empty', 'Copy a video link first, then try again.');
        return;
      }
      onChange(text.trim());
      inputRef?.current?.focus();
      toast.success('Link pasted', 'Press Download to preview your video.');
    } catch {
      toast.error('Clipboard access blocked', 'Use Ctrl/Cmd + V to paste your link instead.');
    }
  };

  return (
    <form className="url-form" onSubmit={(event) => { event.preventDefault(); onSubmit(); }} noValidate>
      <div className={`url-form__field ${error ? 'url-form__field--error' : ''}`}>
        <Link2 className="url-form__link-icon" size={20} aria-hidden="true" />
        <input
          ref={inputRef}
          id="video-url"
          type="url"
          inputMode="url"
          autoComplete="off"
          spellCheck="false"
          placeholder="Paste an Instagram or YouTube video URL..."
          aria-label="Video URL"
          aria-invalid={Boolean(error)}
          aria-describedby={error ? 'url-error' : 'url-hint'}
          value={value}
          onChange={(event) => onChange(event.target.value)}
        />
        <button
          type="button"
          className="url-form__paste"
          onClick={handlePaste}
          title="Paste from clipboard"
          aria-label="Paste link from clipboard"
        >
          <ClipboardPaste size={18} />
          <span>Paste</span>
        </button>
        <button className="button button--primary url-form__submit" type="submit" disabled={loading}>
          {loading ? (
            <>
              <Spinner size={18} label="Fetching..." />
            </>
          ) : (
            <>
              Download <ArrowRight size={18} />
            </>
          )}
        </button>
      </div>

      {error ? (
        <p className="url-form__message url-form__message--error" id="url-error" role="alert">
          <AlertCircle size={15} /> {error}
        </p>
      ) : (
        <p className="url-form__message" id="url-hint">
          Paste a public Instagram link to download, or a YouTube video or Shorts link to preview.
        </p>
      )}
    </form>
  );
}

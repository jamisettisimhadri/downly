import { useCallback, useState } from 'react';
import { getVideoInfo } from '../services/api';
import { validateUrl } from '../utils/url';

export function useVideoLookup() {
  const [urlInput, setUrlInput] = useState('');
  const [video, setVideo] = useState(null);
  const [status, setStatus] = useState('idle');
  const [error, setError] = useState('');
  const [format, setFormat] = useState('mp4');
  const [selectedOption, setSelectedOption] = useState(null);

  const lookup = useCallback(async (value = urlInput) => {
    const validation = validateUrl(value);
    if (!validation.valid) {
      setStatus('error');
      setError(validation.error);
      setVideo(null);
      return false;
    }

    setUrlInput(validation.url);
    setStatus('loading');
    setError('');
    setVideo(null);

    try {
      const result = await getVideoInfo(validation.url);
      setVideo(result);
      setFormat(result.formats?.includes('mp4') ? 'mp4' : result.formats?.[0] || 'mp4');
      setSelectedOption((result.qualities || [])[0] || null);
      setStatus('ready');
      return true;
    } catch (requestError) {
      setStatus('error');
      setError(requestError.message || 'Something went wrong while reading that link.');
      return false;
    }
  }, [urlInput]);

  const clearError = useCallback(() => {
    setError('');
    setStatus((current) => (current === 'error' ? 'idle' : current));
  }, []);

  const reset = useCallback(() => {
    setUrlInput('');
    setVideo(null);
    setStatus('idle');
    setError('');
    setFormat('mp4');
    setSelectedOption(null);
  }, []);

  const changeFormat = useCallback((nextFormat) => {
    setFormat(nextFormat);
    setSelectedOption(null);
  }, []);

  return {
    urlInput,
    setUrlInput,
    video,
    status,
    error,
    format,
    selectedOption,
    setSelectedOption,
    lookup,
    reset,
    clearError,
    changeFormat,
  };
}

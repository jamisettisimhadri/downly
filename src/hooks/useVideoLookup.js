import { useCallback, useEffect, useRef, useState } from 'react';
import { getVideoInfo } from '../services/api';
import { validateUrl } from '../utils/url';

function initialState() {
  return {
    video: null,
    status: 'idle',
    error: '',
    format: 'mp4',
    selectedOption: null,
  };
}

export function useVideoLookup() {
  const [urlInput, setUrlInputState] = useState('');
  const [state, setState] = useState(initialState);
  const activeRequest = useRef({ id: 0, controller: null });

  const abortActiveRequest = useCallback(() => {
    activeRequest.current.controller?.abort();
    activeRequest.current.controller = null;
  }, []);

  useEffect(() => () => abortActiveRequest(), [abortActiveRequest]);

  const clearPreview = useCallback(() => {
    abortActiveRequest();
    activeRequest.current.id += 1;
    setState(initialState());
  }, [abortActiveRequest]);

  const setUrlInput = useCallback((value) => {
    setUrlInputState(value);
  }, []);

  const lookup = useCallback(async (value = urlInput) => {
    const validation = validateUrl(value);

    abortActiveRequest();
    const requestId = activeRequest.current.id + 1;
    const controller = new AbortController();
    activeRequest.current = { id: requestId, controller };

    if (!validation.valid) {
      setState({
        video: null,
        status: 'error',
        error: validation.error,
        format: 'mp4',
        selectedOption: null,
      });
      return false;
    }

    setUrlInputState(validation.url);
    setState({
      video: null,
      status: 'loading',
      error: '',
      format: 'mp4',
      selectedOption: null,
    });

    try {
      const result = await getVideoInfo(validation.url, { signal: controller.signal });
      if (activeRequest.current.id !== requestId) return false;

      const formats = Array.isArray(result.formats) ? result.formats : [];
      const nextFormat = formats.includes('mp4') ? 'mp4' : formats[0] || '';
      const nextOptions = nextFormat === 'mp3' ? result.audioBitrates : result.qualities;

      setState({
        video: result,
        status: 'ready',
        error: '',
        format: nextFormat,
        selectedOption: (nextOptions || [])[0] || null,
      });
      return true;
    } catch (requestError) {
      if (requestError?.name === 'AbortError' || activeRequest.current.id !== requestId) {
        return false;
      }
      setState({
        video: null,
        status: 'error',
        error: requestError.message || 'Something went wrong while reading that link.',
        format: 'mp4',
        selectedOption: null,
      });
      return false;
    } finally {
      if (activeRequest.current.id === requestId) {
        activeRequest.current.controller = null;
      }
    }
  }, [abortActiveRequest, urlInput]);

  const reset = useCallback(() => {
    abortActiveRequest();
    activeRequest.current.id += 1;
    setUrlInputState('');
    setState(initialState());
  }, [abortActiveRequest]);

  const changeFormat = useCallback((nextFormat) => {
    setState((current) => {
      if (!current.video) return { ...current, format: nextFormat, selectedOption: null };
      const options = nextFormat === 'mp3' ? current.video.audioBitrates : current.video.qualities;
      return {
        ...current,
        format: nextFormat,
        selectedOption: (options || [])[0] || null,
      };
    });
  }, []);

  const setSelectedOption = useCallback((option) => {
    setState((current) => ({ ...current, selectedOption: option }));
  }, []);

  return {
    urlInput,
    setUrlInput,
    video: state.video,
    status: state.status,
    error: state.error,
    format: state.format,
    selectedOption: state.selectedOption,
    setSelectedOption,
    lookup,
    reset,
    clearPreview,
    changeFormat,
  };
}

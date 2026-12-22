import { useCallback, useEffect, useRef, useState } from 'react';
import { getVideoInfo } from '../services/api';
import { validateUrl } from '../utils/url';

const IMAGE_OPTION = { label: 'Original', size: '—', note: 'Image' };

function initialState() {
  return {
    video: null,
    status: 'idle',
    error: '',
    format: 'mp4',
    selectedOption: null,
    selectedItemIndex: 0,
  };
}

function optionsForFormat(video, format, itemIndex = 0) {
  const item = video?.mediaItems?.[itemIndex];
  if (format === 'jpg') return [IMAGE_OPTION];
  if (item) return format === 'mp3' ? item.audioBitrates || [] : item.qualities || [];
  return format === 'mp3' ? video?.audioBitrates || [] : video?.qualities || [];
}

function defaultFormatFor(video, itemIndex = 0) {
  const item = video?.mediaItems?.[itemIndex];
  const formats = item ? item.formats || [] : video?.formats || [];
  return formats.includes('mp4') ? 'mp4' : formats[0] || '';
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
        ...initialState(),
        status: 'error',
        error: validation.error,
      });
      return false;
    }

    setUrlInputState(validation.url);
    setState({
      ...initialState(),
      status: 'loading',
    });

    try {
      const result = await getVideoInfo(validation.url, { signal: controller.signal });
      if (activeRequest.current.id !== requestId) return false;
      if (!result) {
        throw new Error('No media details were returned for that link.');
      }

      const nextFormat = defaultFormatFor(result, 0);
      setState({
        video: result,
        status: 'ready',
        error: '',
        format: nextFormat,
        selectedItemIndex: 0,
        selectedOption: optionsForFormat(result, nextFormat, 0)[0] || null,
      });
      return true;
    } catch (requestError) {
      if (requestError?.name === 'AbortError' || activeRequest.current.id !== requestId) {
        return false;
      }
      setState({
        ...initialState(),
        status: 'error',
        error: requestError.message || 'Something went wrong while reading that link.',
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
      return {
        ...current,
        format: nextFormat,
        selectedOption: optionsForFormat(current.video, nextFormat, current.selectedItemIndex)[0] || null,
      };
    });
  }, []);

  const selectItem = useCallback((index) => {
    setState((current) => {
      if (!current.video) return current;
      const nextFormat = defaultFormatFor(current.video, index);
      return {
        ...current,
        selectedItemIndex: index,
        format: nextFormat,
        selectedOption: optionsForFormat(current.video, nextFormat, index)[0] || null,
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
    selectedItemIndex: state.selectedItemIndex,
    setSelectedOption,
    lookup,
    reset,
    clearPreview,
    changeFormat,
    selectItem,
  };
}

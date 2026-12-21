import { useCallback, useEffect, useState } from 'react';
import { SAMPLE_HISTORY } from '../data/mockData';

const STORAGE_KEY = 'downly-history';

function readHistory() {
  try {
    const stored = localStorage.getItem(STORAGE_KEY);
    if (!stored) return SAMPLE_HISTORY;
    const parsed = JSON.parse(stored);
    return Array.isArray(parsed) ? parsed : SAMPLE_HISTORY;
  } catch {
    return SAMPLE_HISTORY;
  }
}

export function useHistory() {
  const [history, setHistory] = useState(readHistory);

  useEffect(() => {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(history));
    } catch {
      // Storage errors should never block the UI.
    }
  }, [history]);

  const addEntry = useCallback((entry) => {
    setHistory((current) => [entry, ...current]);
  }, []);

  const updateEntry = useCallback((id, patch) => {
    setHistory((current) => current.map((item) => (item.id === id ? { ...item, ...patch } : item)));
  }, []);

  const removeEntry = useCallback((id) => {
    setHistory((current) => current.filter((item) => item.id !== id));
  }, []);

  const clearHistory = useCallback(() => setHistory([]), []);

  return { history, addEntry, updateEntry, removeEntry, clearHistory };
}

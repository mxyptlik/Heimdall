'use client';

import { useEffect, useRef, useState } from 'react';
import { THEME_KEY } from '@/lib/theme';

type Theme = 'light' | 'dark';

const STORAGE_KEY = THEME_KEY;

/**
 * Theme control (FE028). The default follows `prefers-color-scheme`; a user
 * choice is stored locally (never a credential) and applied via `data-theme`.
 */
export function ThemeToggle() {
  const [theme, setTheme] = useState<Theme | null>(null);
  const explicit = useRef(false);

  useEffect(() => {
    const media = window.matchMedia('(prefers-color-scheme: dark)');
    function apply(next: Theme) {
      setTheme(next);
      document.documentElement.dataset['theme'] = next;
    }
    function sync() {
      let stored: string | null = null;
      try {
        stored = window.localStorage.getItem(STORAGE_KEY);
      } catch {
        /* Private browsing can deny storage. */
      }
      explicit.current = stored === 'light' || stored === 'dark';
      apply(stored === 'light' || stored === 'dark' ? stored : media.matches ? 'dark' : 'light');
    }
    function onSystemChange() {
      if (!explicit.current) apply(media.matches ? 'dark' : 'light');
    }
    function onStorage(event: StorageEvent) {
      if (event.key === STORAGE_KEY || event.key === null) sync();
    }
    sync();
    media.addEventListener('change', onSystemChange);
    window.addEventListener('storage', onStorage);
    return () => {
      media.removeEventListener('change', onSystemChange);
      window.removeEventListener('storage', onStorage);
    };
  }, []);

  function toggle() {
    const current =
      theme ?? (window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light');
    const next: Theme = current === 'dark' ? 'light' : 'dark';
    setTheme(next);
    explicit.current = true;
    document.documentElement.dataset['theme'] = next;
    try {
      window.localStorage.setItem(STORAGE_KEY, next);
    } catch {
      /* Keep the current choice for this page. */
    }
  }

  return (
    <button
      type="button"
      onClick={toggle}
      disabled={theme === null}
      aria-label={
        theme === null
          ? 'Theme loading'
          : theme === 'dark'
            ? 'Switch to light theme'
            : 'Switch to dark theme'
      }
      className="min-h-11 rounded-sm border border-border bg-transparent px-3 py-2 text-[0.8125rem] text-muted hover:bg-surface-sunken hover:text-ink"
    >
      {theme === null ? 'Theme' : theme === 'dark' ? 'Light' : 'Dark'}
    </button>
  );
}

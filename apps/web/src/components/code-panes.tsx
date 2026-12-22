'use client';

import { useEffect, useRef, useState } from 'react';
import {
  CODE_LANGUAGE_ATTRIBUTE,
  CODE_LANGUAGE_INSTALL,
  CODE_LANGUAGE_LABELS,
  CODE_LANGUAGE_STORAGE_KEY,
  DEFAULT_CODE_LANGUAGE,
  type CodeLanguage,
} from '@/lib/code-language';
import { CodeBlock } from './code-block';

export interface CodeSample {
  readonly language: CodeLanguage;
  readonly code: string;
}

/**
 * Language-aware code panes (W08).
 *
 * Behaviour, and why:
 *
 * - **Every pane is rendered**, so the SSR HTML carries all the code and a reader
 *   without JavaScript sees the default language rather than an empty frame.
 * - **Visibility is attribute-driven** (`data-code-lang` on `<html>`) with a tiny
 *   pre-paint script, so a stored preference applies before the first frame and
 *   there is no flash. Local storage was chosen over a URL parameter because the
 *   docs are statically rendered and a query string would either force dynamic
 *   rendering or disturb every fragment link.
 * - **The tabs are a real `tablist`** with roving tabindex and arrow/Home/End keys,
 *   reusing the same interaction the shared `Tabs` primitive establishes.
 * - **Copy and install text change per language**, so switching is not a recolour
 *   of one snippet: each pane carries its own code and its own install line.
 */
export function CodePanes({
  samples,
  caption,
}: {
  samples: readonly CodeSample[];
  caption?: string;
}) {
  const first = samples[0]?.language ?? DEFAULT_CODE_LANGUAGE;
  const [active, setActive] = useState<CodeLanguage>(first);
  const tabs = useRef<HTMLDivElement>(null);

  // Adopt the pre-paint preference once mounted so the tab state matches what is
  // already visible. Reading it here cannot flash: the attribute is set before
  // paint by the inline script, not by this effect.
  useEffect(() => {
    const applied = document.documentElement.getAttribute(CODE_LANGUAGE_ATTRIBUTE);
    const usable = samples.some((sample) => sample.language === applied);
    if (usable) {
      setActive(applied as CodeLanguage);
      return;
    }
    // The stored preference is not offered on this page — for example a reader chose
    // `api` on the setup page and then opened an article that has no HTTP example.
    // The pre-paint script has already set the attribute, and the stylesheet reveals
    // only the pane matching it, so leaving it alone would hide EVERY pane. Point the
    // attribute at a language this page actually has.
    document.documentElement.setAttribute(CODE_LANGUAGE_ATTRIBUTE, first);
    setActive(first);
  }, [samples, first]);

  function choose(language: CodeLanguage) {
    setActive(language);
    document.documentElement.setAttribute(CODE_LANGUAGE_ATTRIBUTE, language);
    try {
      window.localStorage.setItem(CODE_LANGUAGE_STORAGE_KEY, language);
    } catch {
      // A blocked storage leaves the choice in effect for this page only.
    }
  }

  function move(delta: number) {
    const index = samples.findIndex((sample) => sample.language === active);
    const next = samples[(index + delta + samples.length) % samples.length];
    if (!next) return;
    choose(next.language);
    // Roving tabindex means the selected tab owns tabIndex 0. Moving selection
    // without moving focus would leave the ring and the `aria-selected` state on
    // different buttons, so the keyboard user would appear to be somewhere else.
    tabs.current
      ?.querySelectorAll<HTMLButtonElement>('[role="tab"]')
      [samples.findIndex((sample) => sample.language === next.language)]?.focus();
  }

  return (
    <div className="heimdall-code-panes">
      <div ref={tabs} role="tablist" aria-label="Example language" className="flex flex-wrap gap-1">
        {samples.map((sample) => {
          const selected = sample.language === active;
          return (
            <button
              key={sample.language}
              type="button"
              role="tab"
              data-code-tab={sample.language}
              aria-selected={selected}
              tabIndex={selected ? 0 : -1}
              onClick={() => choose(sample.language)}
              onKeyDown={(event) => {
                if (event.key === 'ArrowRight') move(1);
                else if (event.key === 'ArrowLeft') move(-1);
                else if (event.key === 'Home') choose(samples[0]!.language);
                else if (event.key === 'End') choose(samples[samples.length - 1]!.language);
                else return;
                event.preventDefault();
              }}
              className="cursor-pointer rounded-t-sm border-b-2 border-transparent px-3 py-1.5 text-sm text-muted"
            >
              {CODE_LANGUAGE_LABELS[sample.language]}
            </button>
          );
        })}
      </div>
      {samples.map((sample) => (
        <div
          key={sample.language}
          data-code-pane={sample.language}
          role="tabpanel"
          aria-label={`${CODE_LANGUAGE_LABELS[sample.language]} example`}
        >
          <CodeBlock language={CODE_LANGUAGE_LABELS[sample.language]} code={sample.code} />
          <p className="mt-2 text-xs text-muted">
            Install: <code>{CODE_LANGUAGE_INSTALL[sample.language]}</code>
          </p>
        </div>
      ))}
      {caption ? <p className="text-xs text-muted">{caption}</p> : null}
    </div>
  );
}

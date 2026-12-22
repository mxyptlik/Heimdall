'use client';

import { useState } from 'react';
import { highlight, TOKEN_CLASS } from '@/lib/highlight';

/**
 * A code block with syntax highlighting and a copy action.
 *
 * Highlighting is first-party and lossless: the tokeniser's contract is that the
 * concatenation of every token equals the input, so colour can never alter a
 * sample. Tokens render as React elements, never as HTML, so a sample containing
 * markup is inert text.
 *
 * Copy never injects a real key: the caller supplies placeholders. The label states
 * which language is being copied, the result is announced through `role="status"`,
 * and a clipboard failure offers a manual recovery step rather than failing
 * silently.
 */
export function CodeBlock({
  code,
  language = 'text',
  className,
}: {
  code: string;
  language?: string;
  className?: string;
}) {
  const [status, setStatus] = useState<'idle' | 'copied' | 'failed'>('idle');
  const tokens = highlight(code, language);
  async function copy() {
    try {
      await navigator.clipboard.writeText(code);
      setStatus('copied');
    } catch {
      setStatus('failed');
    }
  }
  return (
    <div className={`my-6 overflow-hidden rounded-lg bg-surface-sunken ${className ?? ''}`.trim()}>
      <div className="flex items-center justify-between gap-4 border-b border-border px-4 py-2 text-xs">
        <span>{language}</span>
        <button
          type="button"
          onClick={copy}
          aria-label={`Copy ${language} example`}
          className="min-h-11 cursor-pointer rounded-sm border border-border bg-transparent px-3 py-2 text-ink hover:bg-surface"
        >
          {status === 'copied' ? 'Copied' : 'Copy code'}
        </button>
      </div>
      <pre
        tabIndex={0}
        aria-label={`${language} example`}
        className="m-0 overflow-x-auto p-5 text-[0.8125rem] leading-[1.8]"
      >
        <code>
          {tokens.map((token, index) => (
            <span key={index} className={TOKEN_CLASS[token.kind]}>
              {token.text}
            </span>
          ))}
        </code>
      </pre>
      <span
        className={status === 'failed' ? 'block px-4 pb-3 text-status-danger-fg' : 'sr-only'}
        role="status"
      >
        {status === 'copied'
          ? 'Code copied to clipboard.'
          : status === 'failed'
            ? 'Clipboard access failed. Select the code and copy it manually.'
            : ''}
      </span>
    </div>
  );
}

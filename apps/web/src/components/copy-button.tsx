'use client';

import { useEffect, useState } from 'react';

/** Clipboard feedback only; the value is never persisted or sent elsewhere. */
export function CopyButton({ text, label = 'Copy' }: { text: string; label?: string }) {
  const [status, setStatus] = useState<'idle' | 'copied' | 'failed'>('idle');
  useEffect(() => setStatus('idle'), [text]);
  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
      setStatus('copied');
    } catch {
      setStatus('failed');
    }
  }
  return (
    <span className="heimdall-copy-control">
      <button type="button" onClick={copy}>
        {status === 'copied' ? 'Copied' : label}
      </button>
      <span
        role="status"
        className={status === 'failed' ? 'heimdall-form-error' : 'heimdall-sr-only'}
      >
        {status === 'copied'
          ? 'Copied to clipboard.'
          : status === 'failed'
            ? 'Clipboard access failed. Select the value and copy it manually.'
            : ''}
      </span>
    </span>
  );
}

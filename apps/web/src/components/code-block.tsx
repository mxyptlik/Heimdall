'use client';

import { useState } from 'react';

export function CodeBlock({ code, language = 'text' }: { code: string; language?: string }) {
  const [status, setStatus] = useState<'idle' | 'copied' | 'failed'>('idle');
  async function copy() {
    try {
      await navigator.clipboard.writeText(code);
      setStatus('copied');
    } catch {
      setStatus('failed');
    }
  }
  return (
    <div className="heimdall-code-block">
      <div className="heimdall-code-toolbar">
        <span>{language}</span>
        <button type="button" onClick={copy} aria-label={`Copy ${language} example`}>
          {status === 'copied' ? 'Copied' : 'Copy code'}
        </button>
      </div>
      <pre tabIndex={0} aria-label={`${language} example`}>
        <code>{code}</code>
      </pre>
      <span
        className={status === 'failed' ? 'heimdall-code-error' : 'heimdall-sr-only'}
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

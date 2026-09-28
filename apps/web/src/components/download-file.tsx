'use client';

import { useState } from 'react';

export function DownloadFile({
  content,
  filename,
  mimeType,
  label,
}: {
  content: string;
  filename: string;
  mimeType: string;
  label: string;
}) {
  const [message, setMessage] = useState('');
  function download() {
    let url: string | null = null;
    try {
      url = URL.createObjectURL(new Blob([content], { type: mimeType }));
      const link = document.createElement('a');
      link.href = url;
      link.download = filename;
      document.body.append(link);
      link.click();
      link.remove();
      const createdUrl = url;
      window.setTimeout(() => URL.revokeObjectURL(createdUrl), 1000);
      setMessage('Download prepared. Check your browser downloads.');
    } catch {
      if (url) URL.revokeObjectURL(url);
      setMessage(
        'The download could not be prepared. Try again in a browser that supports file downloads.',
      );
    }
  }
  return (
    <div>
      <button type="button" onClick={download}>
        {label}
      </button>
      <p role="status">{message}</p>
    </div>
  );
}

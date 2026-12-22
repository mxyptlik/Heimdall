'use client';

import { useState } from 'react';
import { CodeTabs } from './code-tabs';
import { sdkExamples, type ExampleRequest } from '@/lib/request-examples';

export function useRequestExport(defaultProfile: string) {
  const [request, setRequest] = useState<ExampleRequest>({
    applicationProfile: defaultProfile,
    policyRef: '',
    prompt: '',
  });
  function update(event: React.FormEvent<HTMLFormElement>) {
    const data = new FormData(event.currentTarget);
    setRequest({
      applicationProfile: String(data.get('applicationProfile') ?? defaultProfile),
      policyRef: String(data.get('policyRef') ?? ''),
      prompt: String(data.get('prompt') ?? ''),
    });
  }
  return { request, update };
}

export function RequestExport({
  request,
  mode,
}: {
  request: ExampleRequest;
  mode: 'route' | 'json' | 'stream';
}) {
  return (
    <details className="heimdall-request-export">
      <summary>Use this request in your application</summary>
      <p>
        These examples use the fields above. Install the SDK from the{' '}
        <a href="/setup">setup guide</a>, set your server environment variables, and supply a
        published policy reference. Your key is never included. Generate a new idempotency key for
        new work; retain it when recovering the same invocation.
      </p>
      <CodeTabs samples={sdkExamples(request, mode)} />
    </details>
  );
}

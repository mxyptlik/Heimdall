import { CodeTabs } from './code-tabs';
import { sdkExamples } from '@/lib/request-examples';

export function RequestExport({ prompt, stream = false }: { prompt: string; stream?: boolean }) {
  return (
    <details className="heimdall-request-export">
      <summary>Use this request in your application</summary>
      <p>
        These examples use your prompt and the official OpenAI client. See the{' '}
        <a href="/setup">setup guide</a> to install it and set your server environment variables.
        Your key is never included.
      </p>
      <CodeTabs samples={sdkExamples({ prompt }, stream)} />
    </details>
  );
}

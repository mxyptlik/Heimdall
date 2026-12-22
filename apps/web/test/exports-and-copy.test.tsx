import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import ts from 'typescript';
import { HeimdallClient } from '../../../sdk/typescript/src/client';
import { sdkExamples, routeCurl } from '../src/lib/request-examples';
import { CopyButton } from '../src/components/copy-button';
import { CodeBlock } from '../src/components/code-block';
import { demoStatement } from '../src/lib/demo-statement';

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});
const request = {
  applicationProfile: 'chat',
  policyRef: 'policy-example',
  prompt: `What's in $(echo secret)?\n"Quoted" </script>`,
};
const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor as new (
  ...args: string[]
) => (...args: unknown[]) => Promise<void>;

describe('request exports through the actual TypeScript SDK', () => {
  it.each(['route', 'json', 'stream'] as const)(
    'preserves the input and excludes credentials in %s',
    async (mode) => {
      const sample = sdkExamples(request, mode).find((sample) => sample.id === 'typescript')!;
      const compiled = ts
        .transpileModule(sample.code, {
          compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext },
          transformers: {
            before: [
              () => (node) =>
                ts.factory.updateSourceFile(
                  node,
                  node.statements.filter((statement) => !ts.isImportDeclaration(statement)),
                ),
            ],
          },
        })
        .outputText.replace(/export\s*\{\s*\};?/, '');
      const fetcher = vi.fn(async (_url: RequestInfo | URL, _init?: RequestInit) =>
        mode === 'stream'
          ? new Response(
              'data: {"kind":"text","delta":"hello"}\n\ndata: {"kind":"finish","reason":"completed"}\n\n',
              { status: 200, headers: { 'content-type': 'text/event-stream' } },
            )
          : new Response(
              JSON.stringify(
                mode === 'route'
                  ? { candidateId: 'example' }
                  : {
                      status: 'completed',
                      candidateId: 'example',
                      events: [
                        { kind: 'text', delta: 'hello' },
                        { kind: 'finish', reason: 'completed' },
                      ],
                    },
              ),
              { status: 200 },
            ),
      );
      class ExportClient extends HeimdallClient {
        constructor(config: ConstructorParameters<typeof HeimdallClient>[0]) {
          super({ ...config, fetch: fetcher });
        }
      }
      const output = { log: vi.fn(), error: vi.fn() };
      await new AsyncFunction('HeimdallClient', 'process', 'crypto', 'console', compiled)(
        ExportClient,
        {
          env: {
            HEIMDALL_BASE_URL: 'https://gateway.example.test',
            HEIMDALL_API_KEY: 'test-secret',
          },
          stdout: { write: vi.fn() },
        },
        { randomUUID: () => 'request-example' },
        output,
      );
      const body = JSON.parse(String(fetcher.mock.calls[0]?.[1]?.body));
      expect((body.routeRequest ?? body).messages[0].content[0].text).toBe(request.prompt);
      expect(sample.code).not.toContain('test-secret');
      expect(output.error).not.toHaveBeenCalled();
    },
  );
  it('quotes shell data without allowing a prompt apostrophe to end the literal', () => {
    expect(routeCurl(request)).toContain(`What'"'"'s`);
    expect(routeCurl(request)).toContain('$(echo secret)');
    expect(routeCurl(request)).toContain('$HEIMDALL_API_KEY');
  });
});

describe('clipboard and downloaded document boundaries', () => {
  it('copies code verbatim, including leading digits', async () => {
    const write = vi.fn().mockResolvedValue(undefined);
    vi.stubGlobal('navigator', { clipboard: { writeText: write } });
    render(<CodeBlock code="123 + value" language="python" />);
    fireEvent.click(screen.getByRole('button', { name: 'Copy python example' }));
    await screen.findByText('Code copied to clipboard.');
    expect(write).toHaveBeenCalledWith('123 + value');
  });
  it('shows a manual-copy recovery when clipboard access fails', async () => {
    vi.stubGlobal('navigator', {
      clipboard: { writeText: vi.fn().mockRejectedValue(new Error('Denied')) },
    });
    render(<CopyButton text="test-only-secret" label="Copy secret" />);
    fireEvent.click(screen.getByRole('button', { name: 'Copy secret' }));
    expect((await screen.findByRole('status')).textContent).toContain('Select the value');
  });
  it('watermarks and escapes the passive demo statement', () => {
    const document = demoStatement('<img src=x onerror=alert(1)>', {
      demoBalanceMinor: '12.50',
      currency: 'USD',
      payments: [],
    });
    expect(document).toContain('DEMO ONLY — NO MONEY MOVED.');
    expect(document).toContain('&lt;img');
    expect(document).not.toContain('<img');
    expect(document).not.toContain('<script');
    expect(document).toContain("default-src 'none'");
  });
});

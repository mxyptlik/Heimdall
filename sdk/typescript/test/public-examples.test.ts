import { readFileSync } from 'node:fs';
import { describe, expect, it, vi } from 'vitest';
import ts from 'typescript';
import { HeimdallClient } from '../src/client.js';

const source = readFileSync(
  new URL('../../../content/examples/typescript-first-request.ts', import.meta.url),
  'utf8',
);
const compiled = ts
  .transpileModule(source, {
    compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext },
    transformers: {
      before: [
        (_context) => (node) =>
          ts.factory.updateSourceFile(
            node,
            node.statements.filter((statement) => !ts.isImportDeclaration(statement)),
          ),
      ],
    },
  })
  .outputText.replace(/export\s*\{\s*\};?/, '');
const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor as new (
  ...args: string[]
) => (...args: unknown[]) => Promise<void>;

describe('published TypeScript example against the shipped client', () => {
  it.each(['completed', 'interrupted'])(
    'handles %s without confusing interruption for completion',
    async (status) => {
      const fetcher = vi.fn(
        async (_input: RequestInfo | URL, _init?: RequestInit) =>
          new Response(
            JSON.stringify({
              status,
              candidateId: 'example',
              events: [
                { kind: 'text', delta: 'hello', attempt: 'attempt', seq: 0 },
                { kind: 'finish', reason: 'completed', attempt: 'attempt', seq: 1 },
              ],
              attemptsUsed: 1,
            }),
            { status: 200 },
          ),
      );
      class ExampleClient extends HeimdallClient {
        constructor(config: ConstructorParameters<typeof HeimdallClient>[0]) {
          super({ ...config, fetch: fetcher });
        }
      }
      const output = { log: vi.fn(), error: vi.fn() };
      const requestProcess = {
        env: {
          HEIMDALL_BASE_URL: 'https://gateway.example.test',
          HEIMDALL_API_KEY: 'disposable-example',
          HEIMDALL_POLICY_REF: 'policy-example',
        },
        stdout: { write: vi.fn() },
      };
      await new AsyncFunction('HeimdallClient', 'process', 'crypto', 'console', compiled)(
        ExampleClient,
        requestProcess,
        { randomUUID: () => 'example-request' },
        output,
      );
      expect(requestProcess.stdout.write).toHaveBeenCalledWith('hello');
      expect(output.error).toHaveBeenCalledTimes(status === 'interrupted' ? 1 : 0);
      const init = fetcher.mock.calls[0]?.[1] as RequestInit | undefined;
      expect(JSON.parse(String(init?.body)).routeRequest.policyRef).toBe('policy-example');
    },
  );
  it('warns when the response envelope completed but output was truncated', async () => {
    class ExampleClient extends HeimdallClient {
      constructor(config: ConstructorParameters<typeof HeimdallClient>[0]) {
        super({
          ...config,
          fetch: async () =>
            new Response(
              JSON.stringify({
                status: 'completed',
                candidateId: 'example',
                events: [{ kind: 'finish', reason: 'length', attempt: 'attempt', seq: 0 }],
                attemptsUsed: 1,
              }),
              { status: 200 },
            ),
        });
      }
    }
    const output = { log: vi.fn(), error: vi.fn() };
    await new AsyncFunction('HeimdallClient', 'process', 'crypto', 'console', compiled)(
      ExampleClient,
      {
        env: {
          HEIMDALL_BASE_URL: 'https://gateway.example.test',
          HEIMDALL_API_KEY: 'disposable',
          HEIMDALL_POLICY_REF: 'policy-example',
        },
        stdout: { write: vi.fn() },
      },
      { randomUUID: () => 'example-request' },
      output,
    );
    expect(output.error).toHaveBeenCalledWith(expect.stringContaining('truncated'));
  });
  it('surfaces the actual typed error branch', async () => {
    class ExampleClient extends HeimdallClient {
      constructor(config: ConstructorParameters<typeof HeimdallClient>[0]) {
        super({
          ...config,
          fetch: async () =>
            new Response(
              JSON.stringify({
                error: {
                  code: 'POLICY_DENIED',
                  message: 'test refusal',
                  retryable: false,
                  certainty: 'confirmed',
                },
              }),
              { status: 403 },
            ),
        });
      }
    }
    await expect(
      new AsyncFunction('HeimdallClient', 'process', 'crypto', 'console', compiled)(
        ExampleClient,
        {
          env: {
            HEIMDALL_BASE_URL: 'https://gateway.example.test',
            HEIMDALL_API_KEY: 'disposable',
            HEIMDALL_POLICY_REF: 'policy-example',
          },
        },
        { randomUUID: () => 'example-request' },
        console,
      ),
    ).rejects.toThrow('POLICY_DENIED: test refusal');
  });
});

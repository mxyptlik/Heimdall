import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import ts from 'typescript';
import { chatCurl, sdkExamples } from '../src/lib/request-examples';
import { CopyButton } from '../src/components/copy-button';
import { CodeBlock } from '../src/components/code-block';
import { demoStatement } from '../src/lib/demo-statement';

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});
const PROMPT = `What's in $(echo secret)?\n"Quoted" </script>`;
const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor as new (
  ...args: string[]
) => (...args: unknown[]) => Promise<void>;

describe('request exports', () => {
  it.each([false, true])('sends the prompt unchanged, streaming: %s', async (stream) => {
    const sample = sdkExamples({ prompt: PROMPT }, stream).find((s) => s.id === 'typescript')!;
    const code = ts
      .transpileModule(sample.code.replace(/^import .*$/m, ''), {
        compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext },
      })
      .outputText.replace(/export\s*\{\s*\};?/, '');
    const answer = { choices: [{ message: { content: 'hello' }, delta: { content: 'hello' } }] };
    const create = vi.fn(async () => (stream ? [answer] : answer));
    const made = vi.fn();
    class OpenAI {
      chat = { completions: { create } };
      constructor(config: unknown) {
        made(config);
      }
    }
    const said = vi.fn();
    await new AsyncFunction('OpenAI', 'process', 'console', code)(
      OpenAI,
      {
        env: { HEIMDALL_BASE_URL: 'https://h.test', HEIMDALL_API_KEY: 'k' },
        stdout: { write: said },
      },
      { log: said },
    );
    expect(made).toHaveBeenCalledWith({ baseURL: 'https://h.test/v1', apiKey: 'k' });
    expect(create).toHaveBeenCalledWith({
      model: 'auto',
      messages: [{ role: 'user', content: PROMPT }],
      ...(stream ? { stream: true } : {}),
    });
    expect(said).toHaveBeenCalledWith('hello');
  });
  it('quotes shell data without allowing a prompt apostrophe to end the literal', () => {
    const command = chatCurl({ prompt: PROMPT });
    expect(command).toContain(`What'"'"'s`);
    expect(command).toContain('$(echo secret)');
    expect(command).toContain('$HEIMDALL_API_KEY');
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

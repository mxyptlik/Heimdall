import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { PlaygroundComposer } from '../src/components/playground-stream';
import { PolicyRuleEditor } from '../src/components/policy-rule-editor';
import { Input, Select, Textarea } from '../../../packages/ui/src/forms';

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});
describe('one explicit request composer', () => {
  it('preserves non-secret input between output modes and clears the key after an invocation', async () => {
    const fetcher = vi.fn().mockResolvedValue(
      new Response(
        JSON.stringify({
          status: 'completed',
          events: [
            { kind: 'text', delta: 'Answer' },
            { kind: 'finish', reason: 'completed' },
          ],
        }),
      ),
    );
    vi.stubGlobal('fetch', fetcher);
    const { container } = render(<PlaygroundComposer />);
    fireEvent.change(screen.getByLabelText('Policy reference'), { target: { value: 'v1' } });
    fireEvent.change(screen.getByLabelText('Prompt'), { target: { value: 'Hello' } });
    fireEvent.change(screen.getByLabelText('Output mode'), { target: { value: 'stream' } });
    expect((screen.getByLabelText('Prompt') as HTMLTextAreaElement).value).toBe('Hello');
    fireEvent.change(screen.getByLabelText('Output mode'), { target: { value: 'json' } });
    fireEvent.change(screen.getByLabelText('Gateway API key (this session only)'), {
      target: { value: 'test-only-key' },
    });
    expect(fetcher).not.toHaveBeenCalled();
    fireEvent.submit(container.querySelector('form')!);
    await screen.findByText('Invocation completed.');
    expect(
      (screen.getByLabelText('Gateway API key (this session only)') as HTMLInputElement).value,
    ).toBe('');
    expect(JSON.parse(fetcher.mock.calls[0]?.[1].body)).toMatchObject({
      stream: false,
      routeRequest: { policyRef: 'v1', applicationProfile: 'coding-agent' },
    });
    expect(container.textContent).not.toContain('test-only-key');
    expect(fetcher).toHaveBeenCalledTimes(1);
  });
  it('cannot invoke when an existing readiness projection says not ready', () => {
    const fetcher = vi.fn();
    vi.stubGlobal('fetch', fetcher);
    const { container } = render(
      <PlaygroundComposer
        setup={{
          applications: [],
          policies: [],
          errors: [],
          readiness: {
            status: 'not_ready',
            inferenceReady: false,
            checkedAt: 'test',
            components: [],
          },
        }}
      />,
    );
    expect(
      (screen.getByRole('button', { name: 'Invoke (live)' }) as HTMLButtonElement).disabled,
    ).toBe(true);
    fireEvent.submit(container.querySelector('form')!);
    expect(fetcher).not.toHaveBeenCalled();
  });
});
describe('native input constraints and guided policy editing', () => {
  it('preserves native required validation in shared primitives', () => {
    const { container } = render(
      <form>
        <Input inputId="i" describedBy={undefined} required />
        <Textarea inputId="t" describedBy={undefined} required />
        <Select inputId="s" describedBy={undefined} required>
          <option value="">Choose</option>
          <option value="yes">Yes</option>
        </Select>
      </form>,
    );
    expect(container.querySelector('form')?.checkValidity()).toBe(false);
    for (const control of container.querySelectorAll('input, textarea, select'))
      expect((control as HTMLInputElement).validity.valueMissing).toBe(true);
  });
  it('preserves unrelated policy fields and blocks malformed advanced JSON', () => {
    const { container } = render(
      <form>
        <PolicyRuleEditor initialRule={{ quality: { evidence: 'keep' }, allowlist: ['a'] }} />
      </form>,
    );
    fireEvent.change(screen.getByLabelText('Denied candidate IDs (comma separated)'), {
      target: { value: 'b, b' },
    });
    expect(
      JSON.parse((screen.getByLabelText('Review rule (JSON)') as HTMLTextAreaElement).value),
    ).toEqual({ quality: { evidence: 'keep' }, allowlist: ['a'], deniedCandidates: ['b'] });
    fireEvent.change(screen.getByLabelText('Review rule (JSON)'), { target: { value: '[' } });
    expect(container.querySelector('form')?.checkValidity()).toBe(false);
    expect(screen.getByRole('alert').textContent).toContain('JSON object');
  });
});

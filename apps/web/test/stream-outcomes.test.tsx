import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { PlaygroundStream } from '../src/components/playground-stream';
import { parseStreamFrames, terminalState } from '../src/lib/stream-frames';

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});
describe('native stream parsing and terminal meaning', () => {
  it('preserves split CRLF frames, multiline data and text whitespace', () => {
    const first = parseStreamFrames('data: {"kind":"text",\r\ndata: "delta":" hello "}\r');
    expect(first.lines).toEqual([]);
    const second = parseStreamFrames('\n\r\n', first.carry);
    expect(second.lines[0]?.text).toBe(' hello ');
  });
  it('never treats a transport sentinel or malformed event as native completion', () => {
    expect(parseStreamFrames('data: [DONE]\n\n').lines).toEqual([]);
    expect(terminalState(parseStreamFrames('data: null\n\n').lines[0]!)).toBeNull();
    expect(parseStreamFrames('data: malformed\n\n').lines[0]?.text).toBe('malformed');
  });
  it.each(['truncated', 'filtered', 'cancelled', 'budget_exceeded', 'error'])(
    'marks finish %s as incomplete',
    (reason) => {
      const line = parseStreamFrames(`data: ${JSON.stringify({ kind: 'finish', reason })}\n\n`)
        .lines[0]!;
      expect(terminalState(line)?.phase).toBe('stopped');
      expect(terminalState(line)?.note).toContain('incomplete');
    },
  );
  it('distinguishes native completion from error and refusal', () => {
    for (const [event, phase] of [
      [{ kind: 'finish', reason: 'completed' }, 'done'],
      [{ kind: 'error', error: { message: 'Provider unavailable' } }, 'error'],
      [{ kind: 'refused', reason: 'policy' }, 'error'],
    ] as const) {
      expect(
        terminalState(parseStreamFrames(`data: ${JSON.stringify(event)}\n\n`).lines[0]!)?.phase,
      ).toBe(phase);
    }
  });
  it('recognizes the actual gateway event-named failure and interruption frames', () => {
    expect(
      terminalState(
        parseStreamFrames('event: error\ndata: {"error":{"message":"Budget denied"}}\n\n')
          .lines[0]!,
      )?.note,
    ).toContain('Budget denied');
    expect(
      terminalState(
        parseStreamFrames('event: interrupted\ndata: {"interrupted":true,"reason":"deadline"}\n\n')
          .lines[0]!,
      )?.phase,
    ).toBe('stopped');
  });
});

describe('streaming playground', () => {
  function submit() {
    fireEvent.change(screen.getByLabelText('Gateway API key (this session only)'), {
      target: { value: 'test-only-key' },
    });
    fireEvent.change(screen.getByLabelText('Policy reference'), {
      target: { value: 'policy-test' },
    });
    fireEvent.change(screen.getByLabelText('Prompt'), { target: { value: 'Hello' } });
    fireEvent.click(screen.getByRole('button', { name: 'Start stream' }));
  }

  it.each(['completed', 'truncated', 'error', 'missing'])(
    'keeps the prefix and labels %s truthfully',
    async (outcome) => {
      const terminal =
        outcome === 'missing'
          ? ''
          : `data: ${JSON.stringify(outcome === 'error' ? { kind: 'error', error: { message: 'Provider unavailable' } } : { kind: 'finish', reason: outcome })}\n\n`;
      const bytes = new TextEncoder().encode(
        `data: {"kind":"text","delta":"Hello world"}\n\n${terminal}`,
      );
      vi.stubGlobal(
        'fetch',
        vi.fn().mockImplementation(
          async () =>
            new Response(
              new ReadableStream({
                start(controller) {
                  controller.enqueue(bytes);
                  controller.close();
                },
              }),
              { status: 200 },
            ),
        ),
      );
      render(<PlaygroundStream />);
      submit();
      const message =
        outcome === 'completed'
          ? 'Response completed.'
          : outcome === 'missing'
            ? 'The stream ended without a terminal frame; treat the output as incomplete.'
            : outcome === 'error'
              ? /Provider unavailable.*incomplete/
              : /Response ended with truncated/;
      await screen.findByText(message);
      expect(screen.getAllByText('Hello world').length).toBeGreaterThan(0);
      if (outcome !== 'completed') expect(screen.queryByText('Response completed.')).toBeNull();
    },
  );

  it('can cancel while connecting and prevents duplicate submissions', async () => {
    const fetcher = vi.fn(
      (_url, init) =>
        new Promise((_resolve, reject) => {
          init.signal.addEventListener('abort', () => reject(new Error('Aborted')));
        }),
    );
    vi.stubGlobal('fetch', fetcher);
    const { container } = render(<PlaygroundStream />);
    submit();
    fireEvent.submit(container.querySelector('form')!);
    expect(fetcher).toHaveBeenCalledTimes(1);
    expect((screen.getByRole('button', { name: 'Stop' }) as HTMLButtonElement).disabled).toBe(
      false,
    );
    fireEvent.click(screen.getByRole('button', { name: 'Stop' }));
    await screen.findByText(/Stopped by you/);
  });
});

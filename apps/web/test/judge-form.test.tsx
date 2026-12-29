// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { JudgeForm } from '../src/components/workspace/judge-form';
import { setJudge } from '../src/lib/judge-api';

const server = vi.hoisted(() => ({ api: vi.fn() }));
vi.mock('next/cache', () => ({ revalidatePath: vi.fn() }));
vi.mock('../src/lib/workspace-api', () => ({ api: server.api }));
vi.mock('../src/components/workspace/toast', () => ({ useToast: () => vi.fn() }));
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: vi.fn() }) }));

afterEach(() => {
  cleanup();
  server.api.mockReset();
});

const off = { available: true, on: false, model: 'maker/judge', host: 'goodhost', sample: 0.05 };

describe('the judge', () => {
  it('says what is sent, to whom, and what the filter may miss', () => {
    const { container } = render(<JudgeForm workspace="w" saved={off} manages />);
    const said = container.textContent ?? '';
    for (const part of [
      'latest message',
      'answer',
      'maker/judge',
      'goodhost',
      'OpenRouter',
      'may miss',
      'other people’s personal data',
      '5%',
    ])
      expect(said).toContain(part);
    expect(screen.getByRole('button', { name: 'Turn on' })).toBeTruthy();
  });

  it('claims only that judging stores no text, as an idempotent answer is stored', () => {
    const { container } = render(<JudgeForm workspace="w" saved={off} manages />);
    expect(container.textContent).toContain('Judging stores none of it.');
    expect(container.textContent).not.toContain('Heimdall does not store it');
  });

  it('can be turned off, and only by an owner or admin', () => {
    render(<JudgeForm workspace="w" saved={{ ...off, on: true }} manages />);
    expect(screen.getByRole('button', { name: 'Turn off' })).toBeTruthy();
    cleanup();
    render(<JudgeForm workspace="w" saved={off} manages={false} />);
    expect(screen.queryByRole('button')).toBeNull();
  });

  it('sends the model and host the person was shown', async () => {
    server.api.mockResolvedValue({ ok: true, value: off });
    const form = new FormData();
    for (const [name, value] of Object.entries({
      workspace: 'w',
      on: 'true',
      model: 'maker/judge',
      host: 'goodhost',
    }))
      form.set(name, value);
    expect((await setJudge(null, form)).ok).toBe(true);
    expect(server.api).toHaveBeenCalledWith('/v1/workspaces/w/routing/judge', 'PUT', {
      on: true,
      model: 'maker/judge',
      host: 'goodhost',
    });
  });
});

// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ReaderChoiceForm } from '../src/components/workspace/reader-choice-form';
import { setReaderChoice } from '../src/lib/reader-choice-api';

const server = vi.hoisted(() => ({ api: vi.fn() }));
vi.mock('next/cache', () => ({ revalidatePath: vi.fn() }));
vi.mock('../src/lib/workspace-api', () => ({ api: server.api }));
vi.mock('../src/components/workspace/toast', () => ({ useToast: () => vi.fn() }));
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: vi.fn() }) }));

afterEach(cleanup);

const saved = { choice: 'a/gone', default_model: null, models: [], available: false };

describe('a saved decision model that is no longer allowed', () => {
  it('is shown as unavailable and nothing else is preselected', () => {
    render(<ReaderChoiceForm workspace="w" saved={saved} manages />);
    const gone = screen.getByRole<HTMLInputElement>('radio', { name: 'a/gone' });
    expect(gone.checked).toBe(true);
    expect(gone.disabled).toBe(true);
    expect(screen.getByRole<HTMLInputElement>('radio', { name: 'Off' }).checked).toBe(false);
  });

  it('is not replaced by saving without picking', async () => {
    const form = new FormData();
    form.set('workspace', 'w');
    expect((await setReaderChoice(null, form)).ok).toBe(false);
    expect(server.api).not.toHaveBeenCalled();
  });
});

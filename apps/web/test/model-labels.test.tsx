// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, test, vi } from 'vitest';
import { ModelList } from '@/components/workspace/model-list';

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const model = {
  maker: 'acme',
  released: null,
  input_usd_per_million: 1,
  output_usd_per_million: 2,
  context_tokens: 1000,
  can: [],
};
const models = [
  { ...model, id: 'acme/new', name: 'Fresh', new: true, estimated: true },
  {
    ...model,
    id: 'acme/wait',
    name: 'Waiting',
    input_usd_per_million: null,
    output_usd_per_million: null,
    context_tokens: null,
    pending: true,
  },
];

test('labels models, and a pending one is never free or picked', async () => {
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => Response.json({ models, total: 2, next: null })),
  );
  const all = vi.fn();
  render(<ModelList picked={[]} onPick={vi.fn()} onPickAll={all} />);
  await screen.findByText('Details pending');
  expect(screen.getByText('New')).toBeTruthy();
  expect(screen.getByText('Estimated')).toBeTruthy();
  expect(screen.queryByText('Free', { selector: '.hd-price' })).toBeNull();
  expect((screen.getByRole('checkbox', { name: 'Waiting' }) as HTMLInputElement).disabled).toBe(
    true,
  );
  fireEvent.click(screen.getByRole('button', { name: 'Select all shown' }));
  await waitFor(() => expect(all).toHaveBeenCalledWith(['acme/new']));
});

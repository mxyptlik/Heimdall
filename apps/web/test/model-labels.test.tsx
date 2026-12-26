// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, test, vi } from 'vitest';
import { ModelList, ModelPicker } from '@/components/workspace/model-list';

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

describe('models only on the workspace’s connections', () => {
  const listed = (id: string, pending = false) => ({
    id,
    name: id,
    maker: 'openai',
    released: null,
    input_usd_per_million: null,
    output_usd_per_million: null,
    context_tokens: null,
    can: [],
    new: false,
    estimated: false,
    pending,
  });
  const answer = (models: readonly unknown[], own: readonly unknown[]) =>
    vi.fn(async (url: string) =>
      url.startsWith('/v1/workspaces/w1/models')
        ? Response.json({ models: own, total: own.length })
        : Response.json({ models, total: models.length, next: null }),
    );

  it('are shown first, ticked by Select all, and saved names that are gone say so', async () => {
    vi.stubGlobal('fetch', answer([listed('a/one')], [listed('openai/mine')]));
    const { container } = render(
      <ModelPicker
        name="models"
        label="Allowed"
        initial={['openai/old']}
        workspace="w1"
        gone={['openai/old']}
      />,
    );
    await screen.findByRole('checkbox', { name: 'openai/mine' });
    expect(screen.getByText('No longer available')).toBeTruthy();
    expect(screen.getByText('Only on your connections')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Select all shown: Allowed' }));
    const sent = () => container.querySelector<HTMLInputElement>('input[name="models"]')!.value;
    await waitFor(() => expect(sent()).toBe('openai/old\nopenai/mine\na/one'));
  });

  it('pending models do not count toward the most that can be ticked', async () => {
    const pending = Array.from({ length: 250 }, (_, at) => listed(`p/${at}`, true));
    vi.stubGlobal('fetch', answer([listed('a/one'), ...pending], []));
    const onPickAll = vi.fn();
    render(<ModelList picked={[]} onPickAll={onPickAll} workspace="w1" />);
    await screen.findByRole('checkbox', { name: 'a/one' });
    fireEvent.click(screen.getByRole('button', { name: 'Select all shown' }));
    await waitFor(() => expect(onPickAll).toHaveBeenCalledWith(['a/one']));
  });
});

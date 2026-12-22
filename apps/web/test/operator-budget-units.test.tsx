import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import AdminBudgetPage from '../src/app/admin/budget/page';
import { setBudgetCapAction } from '../src/lib/operator-actions';

vi.mock('next/cache', () => ({ revalidatePath: vi.fn() }));
vi.mock('../src/lib/operator-session', () => ({
  requireOperator: async () => ({ cookieHeader: 'fixture-only', csrfToken: 'fixture-csrf' }),
  getOperatorSession: async () => ({ cookieHeader: 'fixture-only', csrfToken: 'fixture-csrf' }),
  operatorApi: async () => ({
    ok: true,
    value: {
      capMinor: '200',
      spentMinor: '0.001',
      outstandingMinor: '0',
      remainingMinor: '199.999',
      currency: 'USD',
    },
  }),
}));
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe('operator budget unit boundary', () => {
  it('labels exact API units and preserves fractional minor values', async () => {
    render(await AdminBudgetPage());
    expect(screen.getByText('200 USD minor units')).not.toBeNull();
    expect(screen.getByText('0.001 USD minor units')).not.toBeNull();
    expect(screen.queryByText('200 USD', { exact: true })).toBeNull();
    expect((screen.getByLabelText('New cap (USD minor units)') as HTMLInputElement).value).toBe(
      '200',
    );
  });
  it('sends the exact advertised minor-unit amount with authenticated CSRF context', async () => {
    const fetcher = vi.fn<typeof fetch>(async () => new Response('{}', { status: 200 }));
    vi.stubGlobal('fetch', fetcher);
    const form = new FormData();
    form.set('capMinor', '200.000000001');
    form.set('reason', 'Controlled unit-boundary regression');
    const result = await setBudgetCapAction(null, form);
    expect(result.ok).toBe(true);
    const options = fetcher.mock.calls[0]?.[1] as RequestInit;
    expect(JSON.parse(options.body as string).capMinor).toBe('200.000000001');
    expect(options.headers).toMatchObject({ 'x-csrf-token': 'fixture-csrf' });
    expect(result.message).toContain('200.000000001 minor units');
  });
});

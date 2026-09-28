import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { AuthForm } from '../src/components/auth-forms';
import { safeReturnTo } from '../src/lib/return-to';

const options = {
  password: true,
  google: true,
  emailDelivery: 'console' as const,
  unavailable: false,
};
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe('authentication flows', () => {
  it('uses an encoded same-site destination for Google and account switching', () => {
    render(
      <AuthForm mode="signin" options={options} returnTo="/console/keys?workspace=ws_alpha" />,
    );
    expect(screen.getByRole('link', { name: 'Continue with Google' }).getAttribute('href')).toBe(
      '/console/v1/auth/login?returnTo=%2Fconsole%2Fkeys%3Fworkspace%3Dws_alpha',
    );
    expect(screen.getByRole('link', { name: 'Create an account' }).getAttribute('href')).toContain(
      'returnTo=%2Fconsole%2Fkeys',
    );
  });

  it('does not offer unconfigured Google or enabled password controls when discovery fails', () => {
    render(
      <AuthForm
        mode="signin"
        options={{ password: false, google: false, emailDelivery: 'disabled', unavailable: true }}
      />,
    );
    expect(screen.queryByRole('link', { name: 'Continue with Google' })).toBeNull();
    expect((screen.getByRole('button', { name: 'Sign in' }) as HTMLButtonElement).disabled).toBe(
      true,
    );
    expect(screen.getByRole('alert').textContent).toContain('gateway is running');
  });

  it('makes an existing account email editable and reports resend errors truthfully', async () => {
    const fetcher = vi
      .fn()
      .mockResolvedValue(
        new Response(
          JSON.stringify({ error: { message: 'Please wait before requesting another code.' } }),
          { status: 429 },
        ),
      );
    vi.stubGlobal('fetch', fetcher);
    render(<AuthForm mode="signin" options={options} />);
    fireEvent.click(screen.getByRole('button', { name: 'Verify an existing account' }));
    const email = screen.getByRole('textbox', { name: 'Email' });
    fireEvent.change(email, { target: { value: 'reader@example.test' } });
    fireEvent.click(screen.getByRole('button', { name: 'Resend verification code' }));
    await waitFor(() => expect(screen.getByRole('alert').textContent).toContain('Please wait'));
    expect(fetcher.mock.calls[0]?.[0]).toBe('/console/v1/auth/email/resend');
    expect(JSON.parse(fetcher.mock.calls[0]?.[1].body)).toEqual({ email: 'reader@example.test' });
    expect(screen.queryByText(/A verification code has been requested/)).toBeNull();
    expect(document.activeElement).toBe(screen.getByRole('heading', { name: 'Verify your email' }));
  });

  it('starts the signup verification cooldown only after a successful response', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('{}', { status: 200 })));
    const { container } = render(<AuthForm mode="signup" options={options} />);
    fireEvent.change(screen.getByRole('textbox', { name: 'Email' }), {
      target: { value: 'new@example.test' },
    });
    fireEvent.submit(container.querySelector('form')!);
    await screen.findByRole('heading', { name: 'Verify your email' });
    expect(
      (screen.getByRole('button', { name: 'Resend in 60s' }) as HTMLButtonElement).disabled,
    ).toBe(true);
    expect(screen.getByRole('status').textContent).toContain('gateway server logs');
  });

  it('uses the recovery and reset endpoints with a bounded numeric code', async () => {
    const fetcher = vi.fn().mockImplementation(async () => new Response('{}', { status: 200 }));
    vi.stubGlobal('fetch', fetcher);
    const { container } = render(<AuthForm mode="signin" options={options} />);
    fireEvent.click(screen.getByRole('button', { name: 'Forgot password?' }));
    fireEvent.change(screen.getByRole('textbox', { name: 'Email' }), {
      target: { value: 'reader@example.test' },
    });
    fireEvent.submit(container.querySelector('form')!);
    await screen.findByRole('heading', { name: 'Choose a new password' });
    expect(fetcher.mock.calls[0]?.[0]).toBe('/console/v1/auth/password/recovery');
    const code = screen.getByRole('textbox', {
      name: 'Six-digit recovery code',
    }) as HTMLInputElement;
    expect(code.maxLength).toBe(6);
    fireEvent.change(code, { target: { value: '123456' } });
    fireEvent.change(screen.getByLabelText('New password'), {
      target: { value: 'a long test password' },
    });
    fireEvent.submit(container.querySelector('form')!);
    await screen.findByRole('heading', { name: 'Sign in' });
    expect(fetcher.mock.calls[1]?.[0]).toBe('/console/v1/auth/password/reset');
    expect(JSON.parse(fetcher.mock.calls[1]?.[1].body)).toEqual({
      email: 'reader@example.test',
      code: '123456',
      password: 'a long test password',
    });
  });
});

describe('same-site auth destinations', () => {
  it.each([
    'https://evil.example',
    '//evil.example',
    '/\\evil.example',
    '/\n/evil.example',
    'javascript:alert(1)',
    null,
  ])('refuses %s', (value) => {
    expect(safeReturnTo(value)).toBe('/console');
  });
  it('preserves safe workspace paths, query strings and fragments', () => {
    expect(safeReturnTo('/console/keys?workspace=ws_alpha#new')).toBe(
      '/console/keys?workspace=ws_alpha#new',
    );
  });
});

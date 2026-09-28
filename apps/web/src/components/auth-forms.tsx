'use client';

import { useEffect, useId, useRef, useState, type FormEvent } from 'react';
import Link from 'next/link';
import type { AuthOptions } from '@/lib/auth-options';
import { safeReturnTo } from '@/lib/return-to';

type Mode = 'signup' | 'signin';

export function AuthForm({
  mode,
  options,
  returnTo = '/console',
}: {
  mode: Mode;
  options: AuthOptions;
  returnTo?: string;
}) {
  const formId = useId();
  const [phase, setPhase] = useState<'form' | 'verify' | 'recovery' | 'reset'>('form');
  const [email, setEmail] = useState('');
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [cooldown, setCooldown] = useState(0);
  const headingRef = useRef<HTMLHeadingElement>(null);
  const destination = safeReturnTo(returnTo);
  const deliveryMessage =
    options.emailDelivery === 'console'
      ? 'For this local deployment, the six-digit code appears in the gateway server logs. Ask the deployment administrator for it.'
      : 'Email-code delivery is not configured for this deployment. Contact its administrator before verification or recovery.';
  useEffect(() => {
    if (phase !== 'form') headingRef.current?.focus();
  }, [phase]);
  useEffect(() => {
    if (cooldown <= 0) return;
    const timer = window.setTimeout(() => setCooldown((value) => Math.max(0, value - 1)), 1000);
    return () => window.clearTimeout(timer);
  }, [cooldown]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setMessage('');
    setError('');
    const data = new FormData(event.currentTarget);
    const body = Object.fromEntries(data.entries());
    if (typeof body['email'] === 'string') setEmail(body['email']);
    const endpoint =
      phase === 'verify'
        ? '/console/v1/auth/email/verify'
        : phase === 'recovery'
          ? '/console/v1/auth/password/recovery'
          : phase === 'reset'
            ? '/console/v1/auth/password/reset'
            : mode === 'signup'
              ? '/console/v1/auth/register'
              : '/console/v1/auth/password/login';
    try {
      const response = await fetch(endpoint, {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify(body),
        credentials: 'same-origin',
      });
      const result = (await response.json()) as { error?: { message?: string } };
      if (!response.ok)
        throw new Error(result.error?.message ?? 'We could not complete that request.');
      if (phase === 'verify') {
        window.location.assign(destination);
        return;
      }
      if (phase === 'form' && mode === 'signup') {
        setPhase('verify');
        setMessage(`Your account is created. ${deliveryMessage}`);
        setCooldown(60);
      } else if (phase === 'recovery') {
        setPhase('reset');
        setMessage(
          `If a verified account exists for this address, a recovery code has been requested. ${deliveryMessage}`,
        );
      } else if (phase === 'reset') {
        setPhase('form');
        setMessage('Password updated. Sign in with your new password.');
      } else if (mode === 'signin') window.location.assign(destination);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Request failed.');
    } finally {
      setBusy(false);
    }
  }

  const heading =
    phase === 'verify'
      ? 'Verify your email'
      : phase === 'recovery'
        ? 'Recover your account'
        : phase === 'reset'
          ? 'Choose a new password'
          : mode === 'signup'
            ? 'Create your account'
            : 'Sign in';
  return (
    <section className="heimdall-auth-card" aria-labelledby="auth-heading">
      <h1 id="auth-heading" tabIndex={-1} ref={headingRef}>
        {heading}
      </h1>
      <p className="heimdall-auth-intro">
        {phase === 'verify'
          ? 'Enter your account email and verification code to continue. Codes expire after ten minutes.'
          : phase === 'recovery'
            ? 'Enter your account email. The response is the same whether or not a verified account exists.'
            : phase === 'reset'
              ? 'Enter your recovery code and a new password of 12–128 characters.'
              : mode === 'signup'
                ? 'Create your Heimdall account. Invite-only access is checked after you verify your email.'
                : 'Sign in to manage your Heimdall workspace.'}
      </p>
      {options.unavailable ? (
        <p className="heimdall-auth-error" role="alert">
          Authentication availability could not be loaded. Check that the gateway is running, then
          reload this page.
        </p>
      ) : null}
      {!options.password && !options.unavailable ? (
        <p role="status">Email/password authentication is disabled for this deployment.</p>
      ) : null}
      {phase === 'form' && options.google ? (
        <>
          <a
            className="heimdall-auth-google"
            href={`/console/v1/auth/login?returnTo=${encodeURIComponent(destination)}`}
          >
            Continue with Google
          </a>
          <div className="heimdall-auth-divider">
            <span>or use email</span>
          </div>
        </>
      ) : null}
      <form onSubmit={submit}>
        {phase === 'form' && mode === 'signup' ? (
          <>
            <label htmlFor={`${formId}-fullName`}>
              Full name
              <input
                id={`${formId}-fullName`}
                name="fullName"
                autoComplete="name"
                required
                maxLength={160}
              />
            </label>
            <label htmlFor={`${formId}-email`}>
              Email
              <input
                id={`${formId}-email`}
                name="email"
                type="email"
                autoComplete="email"
                required
                maxLength={254}
                value={email}
                onChange={(e) => setEmail(e.target.value)}
              />
            </label>
            <label htmlFor={`${formId}-password`}>
              Password
              <input
                id={`${formId}-password`}
                name="password"
                type="password"
                autoComplete="new-password"
                minLength={12}
                maxLength={128}
                required
              />
              <span>Use 12–128 characters. You can paste from your password manager.</span>
            </label>
            <details className="heimdall-auth-optional">
              <summary>Add profile details (optional)</summary>
              <p>You can also update these details in account settings later.</p>
              <label htmlFor={`${formId}-company`}>
                Company or team <span>(optional)</span>
                <input
                  id={`${formId}-company`}
                  name="company"
                  autoComplete="organization"
                  maxLength={160}
                />
              </label>
              <label htmlFor={`${formId}-role`}>
                Role <span>(optional)</span>
                <input
                  id={`${formId}-role`}
                  name="role"
                  autoComplete="organization-title"
                  maxLength={120}
                />
              </label>
              <label htmlFor={`${formId}-intendedUse`}>
                Intended use <span>(optional)</span>
                <input id={`${formId}-intendedUse`} name="intendedUse" maxLength={240} />
              </label>
              <label htmlFor={`${formId}-bio`}>
                Short bio <span>(optional)</span>
                <textarea id={`${formId}-bio`} name="bio" rows={3} maxLength={1000} />
              </label>
            </details>
          </>
        ) : null}
        {phase === 'form' && mode === 'signin' ? (
          <>
            <label htmlFor={`${formId}-email`}>
              Email
              <input
                id={`${formId}-email`}
                name="email"
                type="email"
                autoComplete="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
              />
            </label>
            <label htmlFor={`${formId}-password`}>
              Password
              <input
                id={`${formId}-password`}
                name="password"
                type="password"
                autoComplete="current-password"
                required
              />
            </label>
          </>
        ) : null}
        {phase === 'verify' ? (
          <>
            <label htmlFor={`${formId}-email`}>
              Email
              <input
                id={`${formId}-email`}
                name="email"
                type="email"
                autoComplete="email"
                required
                maxLength={254}
                value={email}
                onChange={(event) => setEmail(event.target.value)}
              />
            </label>
            <label htmlFor={`${formId}-code`}>
              Six-digit code
              <input
                id={`${formId}-code`}
                name="code"
                inputMode="numeric"
                autoComplete="one-time-code"
                pattern="[0-9]{6}"
                minLength={6}
                maxLength={6}
                required
              />
            </label>
          </>
        ) : null}
        {phase === 'recovery' ? (
          <label htmlFor={`${formId}-email`}>
            Email
            <input
              id={`${formId}-email`}
              name="email"
              type="email"
              autoComplete="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
            />
          </label>
        ) : null}
        {phase === 'reset' ? (
          <>
            <input type="hidden" name="email" value={email} />
            <label htmlFor={`${formId}-code`}>
              Six-digit recovery code
              <input
                id={`${formId}-code`}
                name="code"
                inputMode="numeric"
                autoComplete="one-time-code"
                pattern="[0-9]{6}"
                minLength={6}
                maxLength={6}
                required
              />
            </label>
            <label htmlFor={`${formId}-password`}>
              New password
              <input
                id={`${formId}-password`}
                name="password"
                type="password"
                autoComplete="new-password"
                minLength={12}
                maxLength={128}
                required
              />
            </label>
          </>
        ) : null}
        {error ? (
          <p className="heimdall-auth-error" role="alert">
            {error}
          </p>
        ) : null}
        {message ? (
          <p className="heimdall-auth-message" role="status">
            {message}
          </p>
        ) : null}
        {mode === 'signup' && phase === 'form' ? (
          <p className="heimdall-auth-footnote">{deliveryMessage}</p>
        ) : null}
        <button
          className="heimdall-button"
          type="submit"
          disabled={
            busy ||
            !options.password ||
            (mode === 'signup' && phase === 'form' && options.emailDelivery === 'disabled')
          }
          aria-busy={busy || undefined}
        >
          {busy
            ? 'Working…'
            : phase === 'verify'
              ? 'Verify and continue'
              : phase === 'recovery'
                ? 'Send recovery code'
                : phase === 'reset'
                  ? 'Update password'
                  : mode === 'signup'
                    ? 'Create account'
                    : 'Sign in'}
        </button>
      </form>
      {phase === 'verify' ? (
        <button
          className="heimdall-auth-link"
          type="button"
          disabled={
            busy ||
            cooldown > 0 ||
            options.emailDelivery === 'disabled' ||
            !email.trim() ||
            !options.password
          }
          onClick={async () => {
            setBusy(true);
            setError('');
            setMessage('');
            try {
              const response = await fetch('/console/v1/auth/email/resend', {
                method: 'POST',
                headers: { 'content-type': 'application/json' },
                body: JSON.stringify({ email }),
              });
              const result = (await response.json()) as { error?: { message?: string } };
              if (!response.ok)
                throw new Error(
                  result.error?.message ?? 'The code could not be requested. Try again shortly.',
                );
              setCooldown(60);
              setMessage(`A verification code has been requested. ${deliveryMessage}`);
            } catch (cause) {
              setError(cause instanceof Error ? cause.message : 'The code could not be requested.');
            } finally {
              setBusy(false);
            }
          }}
        >
          {cooldown > 0 ? `Resend in ${cooldown}s` : 'Resend verification code'}
        </button>
      ) : null}
      {mode === 'signin' && phase === 'form' ? (
        <>
          <button
            className="heimdall-auth-link"
            type="button"
            disabled={busy || !options.password || options.emailDelivery === 'disabled'}
            onClick={() => {
              setPhase('recovery');
              setMessage('');
              setError('');
            }}
          >
            Forgot password?
          </button>
          <button
            type="button"
            className="heimdall-auth-link"
            disabled={busy || !options.password}
            onClick={() => {
              setPhase('verify');
              setError('');
              setMessage('Enter your account email and request a new verification code if needed.');
            }}
          >
            Verify an existing account
          </button>
        </>
      ) : null}
      {phase !== 'form' ? (
        <button
          className="heimdall-auth-link"
          type="button"
          disabled={busy}
          onClick={() => {
            setPhase('form');
            setMessage('');
            setError('');
          }}
        >
          Back to {mode === 'signup' ? 'sign up' : 'sign in'}
        </button>
      ) : null}
      <p className="heimdall-auth-switch">
        {mode === 'signup' ? (
          <>
            Already have an account?{' '}
            <Link href={`/signin?returnTo=${encodeURIComponent(destination)}`}>Sign in</Link>
          </>
        ) : (
          <>
            New to Heimdall?{' '}
            <Link href={`/signup?returnTo=${encodeURIComponent(destination)}`}>
              Create an account
            </Link>
          </>
        )}
      </p>
      {!(mode === 'signup' && phase === 'form') ? (
        <p className="heimdall-auth-footnote">{deliveryMessage}</p>
      ) : null}
    </section>
  );
}

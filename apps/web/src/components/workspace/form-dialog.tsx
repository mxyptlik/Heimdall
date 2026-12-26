'use client';

import { Dialog } from '@heimdall/ui';
import { useRouter } from 'next/navigation';
import { useState, useTransition } from 'react';
import type { FormEvent, ReactNode } from 'react';
import type { ActionState } from '@/lib/action-state';
import { CopyButton } from '../copy-button';
import { FormState, useFormState } from './save-hold';
import { useToast } from './toast';

export type Action = (before: ActionState | null, form: FormData) => Promise<ActionState>;
export type Fields = Readonly<Record<string, string | null | undefined>>;

/** Sends a form without clearing it, so nothing typed is lost when the server says no. */
export function useSend(action: Action, fields: Fields, done: (result: ActionState) => void) {
  const [pending, start] = useTransition();
  const [error, setError] = useState<string | null>(null);
  function send(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    for (const [name, value] of Object.entries(fields)) if (value) form.set(name, value);
    setError(null);
    start(async () => {
      let result: ActionState;
      try {
        result = await action(null, form);
      } catch {
        result = {
          ok: false,
          message: 'No answer came back. Reload the page to see whether it was saved.',
        };
      }
      if (result.ok) done(result);
      else setError(result.message);
    });
  }
  return { send, pending, error, clear: () => setError(null) };
}

/**
 * A button that opens a short form in a window over the page.
 *
 * It closes itself once the change is saved. When there is something to copy, such as a new key,
 * it stays open until the person says they have it.
 */
export function FormDialog({
  trigger,
  look = 'quiet',
  title,
  children,
  action,
  fields = {},
  submit,
  danger = false,
  goTo,
  after,
}: {
  trigger: ReactNode;
  look?: 'main' | 'quiet' | 'link' | 'danger';
  title: string;
  children?: ReactNode;
  action: Action;
  fields?: Fields;
  submit: string;
  danger?: boolean;
  /** Where to go once it is done, when this page will be gone. */
  goTo?: string;
  /** Shown under a new key. */
  after?: (secret: string) => ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const [typed, setTyped] = useState(false);
  const [leaving, setLeaving] = useState(false);
  const [kept, setKept] = useState<ActionState | null>(null);
  const toast = useToast();
  const router = useRouter();
  const { held, state } = useFormState(() => setTyped(true));

  function shut() {
    setOpen(false);
    setTyped(false);
    setLeaving(false);
    setKept(null);
    clear();
  }
  const { send, pending, error, clear } = useSend(action, fields, (result) => {
    if (result.secret || result.copy) {
      setKept(result);
      return;
    }
    shut();
    toast(result.message);
    if (goTo) router.push(goTo);
  });
  const secret = kept?.secret;

  return (
    <>
      <button type="button" className={`hd-btn hd-btn--${look}`} onClick={() => setOpen(true)}>
        {trigger}
      </button>
      <Dialog
        open={open}
        title={secret ? 'Copy your new key now' : title}
        closable={!pending && !secret}
        onClose={() => (typed && !kept && !leaving ? setLeaving(true) : shut())}
      >
        {kept ? (
          <div className="grid gap-4">
            <p>
              {secret
                ? 'This is the only time it is shown. Keep it like a password.'
                : kept.message}
            </p>
            <div className="hd-secret">
              <output aria-label={secret ? 'New API key' : 'Link'}>{secret ?? kept.copy}</output>
              <CopyButton
                text={secret ?? kept.copy ?? ''}
                label={secret ? 'Copy key' : 'Copy link'}
              />
            </div>
            {secret && kept.message ? <p className="hd-hint">{kept.message}</p> : null}
            {secret && after ? after(secret) : null}
            <div className="hd-dialog-end">
              <button type="button" className="hd-btn hd-btn--main" onClick={shut}>
                {secret ? 'I have saved it' : 'Done'}
              </button>
            </div>
          </div>
        ) : (
          <FormState.Provider value={state}>
            <form onSubmit={send} onChange={() => setTyped(true)} className="grid gap-5">
              {children}
              {error ? (
                <p role="alert" className="hd-error">
                  {error}
                </p>
              ) : null}
              {leaving ? (
                <div className="hd-dialog-end" role="alert">
                  <span className="mr-auto">Close without saving?</span>
                  <button
                    type="button"
                    className="hd-btn hd-btn--quiet"
                    onClick={() => setLeaving(false)}
                  >
                    Keep editing
                  </button>
                  <button type="button" className="hd-btn hd-btn--danger" onClick={shut}>
                    Close it
                  </button>
                </div>
              ) : (
                <div className="hd-dialog-end">
                  <button
                    type="button"
                    className="hd-btn hd-btn--quiet"
                    disabled={pending}
                    onClick={shut}
                    {...(danger ? { 'data-autofocus': true } : {})}
                  >
                    Cancel
                  </button>
                  <button
                    type="submit"
                    className={`hd-btn hd-btn--${danger ? 'danger' : 'main'}`}
                    disabled={pending || held}
                    aria-busy={pending || undefined}
                  >
                    {pending ? 'Working…' : submit}
                  </button>
                </div>
              )}
            </form>
          </FormState.Provider>
        )}
      </Dialog>
    </>
  );
}

/** A button that does one harmless thing at once. */
export function ActionButton({
  action,
  fields,
  children,
}: {
  action: Action;
  fields: Fields;
  children: ReactNode;
}) {
  const toast = useToast();
  const { send, pending, error } = useSend(action, fields, (result) => toast(result.message));
  return (
    <form onSubmit={send} className="m-0">
      <button type="submit" className="hd-btn hd-btn--quiet" disabled={pending}>
        {pending ? 'Working…' : children}
      </button>
      {error ? (
        <p role="alert" className="hd-error">
          {error}
        </p>
      ) : null}
    </form>
  );
}

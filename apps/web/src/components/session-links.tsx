'use client';

import { useEffect, useState } from 'react';
import Link from 'next/link';

/**
 * Session-aware actions for the public chrome.
 *
 * **Client-side on purpose.** The public pages are statically generated, and reading the
 * session cookie while rendering would make every one of them dynamic — a real cost paid
 * on every page view to change two links. So the server sends the signed-out state, and
 * this swaps once the session is known.
 *
 * The consequence is deliberate and worth stating: a signed-in visitor sees "Sign in" for
 * the moment before hydration. Nothing is claimed that is not true — the links are the
 * same ones the server rendered — and the alternative is trading static generation for a
 * cosmetic detail.
 *
 * A failed probe is treated as signed out. Signing out is on the workspace pages.
 */
export function SessionLinks() {
  const [signedIn, setSignedIn] = useState(false);

  useEffect(() => {
    let active = true;
    const controller = new AbortController();
    fetch('/auth/me', {
      headers: { accept: 'application/json' },
      credentials: 'same-origin',
      cache: 'no-store',
      signal: controller.signal,
    })
      .then((response) => {
        if (active) setSignedIn(response.ok);
      })
      .catch(() => {
        // An unreachable gateway is "signed out", never a guess.
      });
    return () => {
      active = false;
      controller.abort();
    };
  }, []);

  if (!signedIn) {
    return (
      <>
        <Link className="text-ink no-underline" href="/workspaces">
          Sign in
        </Link>
        <Link
          className="inline-flex min-h-11 items-center justify-center gap-2 rounded-md border border-accent bg-accent px-3 py-2.5 text-[0.8125rem] font-semibold text-on-accent no-underline max-narrow:px-3"
          href="/docs/getting-started"
        >
          Start building
        </Link>
      </>
    );
  }

  return (
    <Link className="text-ink no-underline" href="/workspaces">
      Workspaces
    </Link>
  );
}

'use client';

import Link from 'next/link';
import { useRef } from 'react';
import { signOut } from '@/lib/workspace-actions';

export function AccountMenu({ email }: { email: string }) {
  const ref = useRef<HTMLDetailsElement>(null);
  const close = () => {
    if (ref.current) ref.current.open = false;
  };
  return (
    <details
      ref={ref}
      className="hd-menu"
      onBlur={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget)) close();
      }}
      onKeyDown={(event) => {
        if (event.key !== 'Escape') return;
        close();
        ref.current?.querySelector('summary')?.focus();
      }}
    >
      <summary aria-label={`Account: ${email}`}>
        <span className="max-w-44 truncate">{email}</span>
        <span aria-hidden="true">▾</span>
      </summary>
      <div>
        <Link href="/workspaces?all=1" onClick={close}>
          Your workspaces
        </Link>
        <form action={signOut} className="m-0">
          <button type="submit">Sign out</button>
          <button type="submit" name="everywhere" value="true">
            Sign out on every device
          </button>
        </form>
      </div>
    </details>
  );
}

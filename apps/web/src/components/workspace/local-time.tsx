'use client';

import { useEffect, useState } from 'react';

/** A moment in the reader's own time zone. The server cannot know it, so it first shows UTC. */
export function LocalTime({ at, only }: { at: string | null; only?: 'date' }) {
  const [shown, setShown] = useState<string | null>(null);
  useEffect(() => {
    if (!at) return;
    const date = { day: 'numeric', month: 'short', year: 'numeric' } as const;
    const time = { hour: '2-digit', minute: '2-digit' } as const;
    setShown(
      new Intl.DateTimeFormat(undefined, only === 'date' ? date : { ...date, ...time }).format(
        new Date(at),
      ),
    );
  }, [at, only]);
  if (!at) return <>—</>;
  const utc = only === 'date' ? at.slice(0, 10) : `${at.slice(0, 16).replace('T', ' ')} UTC`;
  return (
    <time dateTime={at} title={`${at.slice(0, 19).replace('T', ' ')} UTC`}>
      {shown ?? utc}
    </time>
  );
}

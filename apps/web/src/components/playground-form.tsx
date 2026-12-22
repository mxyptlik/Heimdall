'use client';

import { PlaygroundComposer } from './playground-stream';

/** The JSON entry point shares the composer and output semantics with streaming. */
export function PlaygroundForm() {
  return <PlaygroundComposer initialMode="json" />;
}

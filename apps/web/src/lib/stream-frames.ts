export interface StreamLine {
  kind: string;
  text: string;
  payload: Record<string, unknown> | null;
}
export interface TerminalState {
  phase: 'done' | 'stopped' | 'error';
  note: string;
}

/** SSE data fields may span lines and transport chunks. Sentinels are not native success evidence. */
export function parseStreamFrames(
  chunk: string,
  carry = '',
): { lines: StreamLine[]; carry: string } {
  const frames = (carry + chunk).split(/\r?\n\r?\n|\r\r/);
  const nextCarry = frames.pop() ?? '';
  if (nextCarry.length > 1024 * 1024)
    throw new Error(
      'A stream frame exceeded the display limit. Treat delivered output as incomplete.',
    );
  const lines: StreamLine[] = [];
  for (const frame of frames) {
    const eventName = frame
      .split(/\r\n|\n|\r/)
      .find((line) => line.startsWith('event:'))
      ?.slice(6)
      .trim();
    const data = frame
      .split(/\r\n|\n|\r/)
      .filter((line) => line.startsWith('data:'))
      .map((line) => line.slice(5).replace(/^ /, ''))
      .join('\n');
    if (!data || data.trim() === '[DONE]') continue;
    try {
      const parsed: unknown = JSON.parse(data);
      if (typeof parsed !== 'object' || parsed === null || Array.isArray(parsed))
        throw new Error('Not an event');
      const payload = parsed as Record<string, unknown>;
      const kind = typeof payload.kind === 'string' ? payload.kind : eventName || 'event';
      const text =
        typeof payload.delta === 'string'
          ? payload.delta
          : typeof payload.reason === 'string'
            ? payload.reason
            : JSON.stringify(payload);
      lines.push({ kind, text, payload });
    } catch {
      lines.push({ kind: 'unparsed', text: data, payload: null });
    }
  }
  return { lines, carry: nextCarry };
}

export function terminalState(line: StreamLine): TerminalState | null {
  if (line.kind === 'error') {
    const error = line.payload?.error as { message?: unknown; uncertain?: unknown } | undefined;
    return {
      phase: 'error',
      note: `${typeof error?.message === 'string' ? error.message : 'The gateway reported a stream error.'} Delivered output is incomplete. The attempt may incur a charge; no retry was started.`,
    };
  }
  if (line.kind === 'finish') {
    if (line.payload?.reason === 'completed') return { phase: 'done', note: 'Response completed.' };
    return {
      phase: 'stopped',
      note: `Response ended with ${line.text}. Treat delivered output as incomplete; no retry was started.`,
    };
  }
  if (line.kind === 'interrupted')
    return {
      phase: 'stopped',
      note: `The gateway interrupted this response: ${line.text}. Delivered output is incomplete; no retry was started.`,
    };
  if (line.kind === 'refused' || line.kind === 'terminal')
    return {
      phase: 'error',
      note: 'An unsupported terminal frame was received. A completed response could not be established.',
    };
  return null;
}

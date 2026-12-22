export interface InvocationPresentation {
  readonly ok: boolean;
  readonly message: string;
  readonly status: 'completed' | 'interrupted' | 'incomplete' | 'failed';
  readonly candidateId?: string;
  readonly text?: string;
  readonly uncertain?: boolean;
}

/** Interpret the native envelope and its finish evidence, never infer success from HTTP 200. */
export function presentInvocation(value: unknown): InvocationPresentation {
  if (!value || typeof value !== 'object' || Array.isArray(value)) {
    return {
      ok: false,
      status: 'failed',
      message: 'The gateway returned an invalid invocation result.',
    };
  }
  const body = value as Record<string, unknown>;
  const events = Array.isArray(body.events)
    ? body.events.filter(
        (event): event is Record<string, unknown> =>
          !!event && typeof event === 'object' && !Array.isArray(event),
      )
    : [];
  const text = events
    .filter((event) => event.kind === 'text' && typeof event.delta === 'string')
    .map((event) => event.delta)
    .join('');
  const output = {
    text,
    ...(typeof body.candidateId === 'string' ? { candidateId: body.candidateId } : {}),
  };
  if (body.status === 'interrupted') {
    return {
      ...output,
      ok: false,
      status: 'interrupted',
      uncertain: true,
      message:
        'Invocation was interrupted. The delivered prefix is preserved; no new invocation was started. Check request activity before retrying.',
    };
  }
  if (body.status !== 'completed') {
    return {
      ...output,
      ok: false,
      status: 'failed',
      message:
        'The gateway returned an unsupported invocation status. Completion could not be established.',
    };
  }
  const finish = [...events]
    .reverse()
    .find((event) => event.kind === 'finish' || event.kind === 'error');
  if (finish?.kind !== 'finish' || finish.reason !== 'completed') {
    return {
      ...output,
      ok: false,
      status: 'incomplete',
      message: `The response ${finish?.kind === 'finish' && typeof finish.reason === 'string' ? `ended with ${finish.reason}` : 'has no successful finish evidence'}. Treat delivered output as incomplete; no new invocation was started.`,
    };
  }
  return { ...output, ok: true, status: 'completed', message: 'Invocation completed.' };
}

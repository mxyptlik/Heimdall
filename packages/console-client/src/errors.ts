// Typed console client errors (FE012). The wire contract is the console
// error envelope; this maps it to a stable client-side class without exposing
// server internals.
import type { ConsoleError, ConsoleErrorCode } from '@heimdall/console-contracts';

export class ConsoleClientError extends Error {
  readonly code: ConsoleErrorCode;
  readonly status: number;
  readonly retryable: boolean;
  readonly requestId: string;
  readonly field: string | undefined;
  readonly simulated: boolean;

  constructor(error: ConsoleError, status: number, simulated = false) {
    super(error.message);
    this.name = 'ConsoleClientError';
    this.code = error.code;
    this.status = status;
    this.retryable = error.retryable;
    this.requestId = error.requestId;
    this.field = error.field;
    this.simulated = simulated;
  }

  /** True when the failure means the browser session must be re-established. */
  get requiresSignIn(): boolean {
    return this.code === 'UNAUTHENTICATED' || this.code === 'SESSION_EXPIRED';
  }
}

export type ConsoleResult<T> =
  | {
      readonly ok: true;
      readonly value: T;
      readonly requestId: string;
      readonly simulated: boolean;
    }
  | { readonly ok: false; readonly error: ConsoleClientError };

export function parseConsoleError(body: unknown, status: number): ConsoleError {
  const candidate = (body as { error?: Partial<ConsoleError> } | null)?.error;
  if (
    candidate &&
    typeof candidate.code === 'string' &&
    typeof candidate.message === 'string' &&
    typeof candidate.requestId === 'string'
  ) {
    return {
      code: candidate.code as ConsoleErrorCode,
      message: candidate.message,
      requestId: candidate.requestId,
      retryable: candidate.retryable ?? status >= 500,
      ...(candidate.field === undefined ? {} : { field: candidate.field }),
    };
  }
  // Unparseable/unexpected body: never invent a success; keep the transport status.
  return {
    code: status === 401 ? 'UNAUTHENTICATED' : 'INTERNAL',
    message: `HTTP ${status}`,
    requestId: 'unknown',
    retryable: status >= 500,
  };
}

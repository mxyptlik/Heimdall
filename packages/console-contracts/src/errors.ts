// Console error vocabulary and HTTP mapping (FE010). Codes are the contract;
// statuses are the transport projection. No error carries a secret, a raw
// prompt, or a provider internal.
import type { ConsoleError, ConsoleErrorCode } from './generated/types.js';

export type { ConsoleError, ConsoleErrorCode } from './generated/types.js';

export interface ConsoleErrorBody {
  readonly error: ConsoleError;
}

const STATUS: Record<ConsoleErrorCode, number> = {
  UNAUTHENTICATED: 401,
  SESSION_EXPIRED: 401,
  FORBIDDEN: 403,
  NOT_FOUND: 404,
  INVALID_REQUEST: 400,
  CONFLICT: 409,
  STALE_REVISION: 409,
  GONE: 410,
  RATE_LIMITED: 429,
  POLICY_WIDENING_DENIED: 422,
  ENDPOINT_REJECTED: 422,
  SECRET_WRITE_ONLY: 400,
  DEMO_MODE_ONLY: 400,
  CATALOG_UNAVAILABLE: 503,
  PROVIDER_UNAVAILABLE: 502,
  INTERNAL: 500,
};

/** Retryability is a property of the code, not the caller's guess. */
const RETRYABLE: Partial<Record<ConsoleErrorCode, boolean>> = {
  RATE_LIMITED: true,
  CATALOG_UNAVAILABLE: true,
  PROVIDER_UNAVAILABLE: true,
  INTERNAL: true,
};

export function httpStatusForConsoleError(code: ConsoleErrorCode): number {
  return STATUS[code] ?? 500;
}

export function makeConsoleError(
  code: ConsoleErrorCode,
  message: string,
  requestId: string,
  field?: string,
): ConsoleErrorBody {
  return {
    error: {
      code,
      message,
      requestId,
      retryable: RETRYABLE[code] ?? false,
      ...(field === undefined ? {} : { field }),
    },
  };
}

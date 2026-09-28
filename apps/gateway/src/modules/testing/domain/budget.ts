// Paid-test budget domain (FE073). One aggregate cap in USD across every paid
// test call — provider completion, classifier and evaluation — including retries.
// Reservation happens before dispatch; an uncertain outcome keeps the reservation
// rather than freeing it, so a crash or a disconnect cannot quietly restore
// budget. Exact decimal arithmetic in scaled nanos.
export type BudgetCategory = 'provider' | 'classifier' | 'evaluation';

export interface BudgetState {
  readonly currency: string;
  readonly capMinor: string;
  readonly spentMinor: string;
  readonly outstandingMinor: string;
}

export interface BudgetVerdict {
  readonly allowed: boolean;
  readonly reason: string;
  readonly remainingMinor: string;
}

/** Parse an exact decimal (minor units) into scaled nanos. */
export function toScaledNanos(amount: string): bigint | null {
  const match = /^(\d+)(?:\.(\d+))?$/.exec(amount.trim());
  if (!match) return null;
  const whole = match[1] as string;
  const fraction = match[2] ?? '';
  return BigInt(`${whole}${fraction.padEnd(9, '0').slice(0, 9)}`);
}

export function fromScaledNanos(nanos: bigint): string {
  const negative = nanos < 0n;
  const abs = negative ? -nanos : nanos;
  const whole = abs / 1_000_000_000n;
  const fraction = (abs % 1_000_000_000n).toString().padStart(9, '0').replace(/0+$/, '');
  return `${negative ? '-' : ''}${whole}${fraction ? `.${fraction}` : ''}`;
}

/**
 * Canonical decimal form. Postgres `numeric` preserves the input scale (0.40 vs
 * 0.4), so values read back are normalised to one stable representation that
 * matches the exact-arithmetic helpers.
 */
export function normalizeDecimal(value: string): string {
  const trimmed = value.trim();
  const nanos = toScaledNanos(trimmed.endsWith('.') ? trimmed.slice(0, -1) : trimmed);
  return nanos === null ? value : fromScaledNanos(nanos);
}

/**
 * Decide whether a new paid call may proceed. The check counts confirmed spend
 * PLUS outstanding reservations (reserved + uncertain), so concurrent callers
 * cannot each see the full remaining budget and overcommit.
 */
export function admitPaidCall(state: BudgetState, requestedMinor: string): BudgetVerdict {
  const cap = toScaledNanos(state.capMinor);
  const spent = toScaledNanos(state.spentMinor);
  const outstanding = toScaledNanos(state.outstandingMinor);
  const requested = toScaledNanos(requestedMinor);
  if (cap === null || spent === null || outstanding === null || requested === null) {
    // An unparseable amount or an unknown price must not be treated as zero.
    return {
      allowed: false,
      reason: 'amounts must be exact non-negative decimals',
      remainingMinor: '0',
    };
  }
  const remaining = cap - spent - outstanding;
  if (requested <= 0n) {
    return {
      allowed: false,
      reason: 'requested amount must be positive',
      remainingMinor: fromScaledNanos(remaining),
    };
  }
  if (requested > remaining) {
    return {
      allowed: false,
      reason: `would exceed the aggregate test budget (remaining ${fromScaledNanos(remaining)} ${state.currency})`,
      remainingMinor: fromScaledNanos(remaining),
    };
  }
  return {
    allowed: true,
    reason: 'within the aggregate test budget',
    remainingMinor: fromScaledNanos(remaining),
  };
}

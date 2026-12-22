// Isolated mock-billing domain (FE027). Sandbox only: no payment gateway, no
// card/bank data, and no path from a demo balance to a real budget, entitlement
// or enforced limit. Scenario outcomes are deterministic so tests and demos are
// reproducible without a processor.
import { randomUUID } from 'node:crypto';

export type DemoScenario = 'success' | 'declined' | 'pending' | 'cancelled';
export type DemoPaymentStatus = 'succeeded' | 'declined' | 'pending' | 'cancelled';

export interface DemoPlan {
  readonly planId: string;
  readonly name: string;
  readonly description: string;
  readonly demoOnly: true;
}

export interface DemoPayment {
  readonly paymentId: string;
  readonly kind: 'top-up' | 'subscription' | 'refund';
  readonly amountMinor: string;
  readonly currency: string;
  readonly status: DemoPaymentStatus;
  readonly createdAt: Date;
  readonly demoOnly: true;
  readonly idempotencyKey: string | null;
}

export const DEMO_NOTICE = 'Demo billing — no charge. Illustrative only; not published pricing.';

/** Deterministic scenario → status mapping: no processor, no randomness. */
export function statusForScenario(scenario: DemoScenario): DemoPaymentStatus {
  switch (scenario) {
    case 'success':
      return 'succeeded';
    case 'declined':
      return 'declined';
    case 'pending':
      return 'pending';
    case 'cancelled':
      return 'cancelled';
  }
}

/** Only a successful top-up credits the demo ledger. */
export function creditsBalance(status: DemoPaymentStatus): boolean {
  return status === 'succeeded';
}

export function newPaymentId(): string {
  return `pay_${randomUUID().replace(/-/g, '').slice(0, 20)}`;
}

/** Exact decimal addition over minor units represented as strings. */
export function addMinor(a: string, b: string): string {
  const parse = (value: string): bigint => {
    if (!/^-?\d+(\.\d+)?$/.test(value)) throw new Error(`invalid decimal: ${value}`);
    const negative = value.startsWith('-');
    const [whole = '0', fraction = ''] = (negative ? value.slice(1) : value).split('.');
    const scaled = BigInt(`${whole}${fraction.padEnd(9, '0').slice(0, 9)}`);
    return negative ? -scaled : scaled;
  };
  const total = parse(a) + parse(b);
  const negative = total < 0n;
  const abs = negative ? -total : total;
  const whole = abs / 1_000_000_000n;
  const fraction = (abs % 1_000_000_000n).toString().padStart(9, '0').replace(/0+$/, '');
  return `${negative ? '-' : ''}${whole}${fraction ? `.${fraction}` : ''}`;
}

export function isNonNegativeDecimal(value: string): boolean {
  return /^\d+(\.\d+)?$/.test(value);
}

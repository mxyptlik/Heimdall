// The HTTP layer's view of the durable invocation store (R-13, W18 P1).
//
// The two shapes are different on purpose: the store speaks positional
// `reserveBudget(tenantId, amount, state, cap, expiresAtIso)`, while the HTTP deps speak a
// named `{ tenantId, amount, cap, ttlMs }` so a call site cannot mis-order five positional
// arguments. This is the one place that maps between them.
//
// It is extracted rather than written inline at the composition root because a second
// hand-written copy — in a test, say — is how the two drift apart, and a drift here is a
// budget that is silently not held while every test still passes. That is precisely the
// failure this path exists to prevent.
import type { TenantId } from '@heimdall/contracts';

/** The subset of the durable store this adapter needs. */
export interface InvocationStoreLike {
  claimAttempt(inputs: {
    tenantId: string;
    endpoint: string;
    idempotencyKey: string;
    payloadHash: string;
    leaseOwner: string;
    leaseTtlMs: number;
    nowIso: string;
    decisionId?: string;
  }): Promise<
    | { ok: true; value: { status: 'claimed' | 'duplicate'; claimId: number } }
    | { ok: false; error: unknown }
  >;
  committedSpendMinor(
    tenantId: TenantId,
  ): Promise<{ confirmedMinor: string; uncertainMinor: string; currency: string | null }>;
  heldBudgetMinor(tenantId: TenantId, currency: string): Promise<{ amount: string; count: number }>;
  reserveBudget(
    tenantId: TenantId,
    amount: unknown,
    state: 'reserved' | 'confirmed' | 'uncertain',
    cap?: unknown,
    expiresAtIso?: string,
  ): Promise<number>;
  releaseBudgetReservation(id: number, tenantId: TenantId): Promise<unknown>;
  sweepExpiredReservations(): Promise<number>;
}

export function invocationStoreDeps(store: InvocationStoreLike) {
  return {
    claimAttempt: (inputs: Parameters<InvocationStoreLike['claimAttempt']>[0]) =>
      store.claimAttempt(inputs),
    committedSpendMinor: (tenantId: string) => store.committedSpendMinor(tenantId as TenantId),
    /*
     * Budget held by in-flight attempts.
     *
     * Read as the ledger's `reservedActive` and written as a pre-dispatch reservation, so two
     * concurrent requests for one tenant see each other. Without the write, the cap only sees
     * settled spend and simultaneous requests each observe the same headroom.
     */
    heldBudgetMinor: (tenantId: string, currency: string) =>
      store.heldBudgetMinor(tenantId as TenantId, currency).then((held) => held.amount),
    reserveBudget: async ({
      tenantId,
      amount,
      cap,
      ttlMs,
    }: {
      tenantId: string;
      amount: { currency: string; amount: string };
      cap: { currency: string; amount: string };
      ttlMs: number;
    }) => {
      try {
        const id = await store.reserveBudget(
          tenantId as TenantId,
          amount,
          'reserved',
          cap,
          new Date(Date.now() + ttlMs).toISOString(),
        );
        return { ok: true as const, id };
      } catch (error) {
        const message = String((error as Error).message ?? error);
        // A cap refusal is a decision; anything else is the guard being unavailable, and
        // those must not wear the same code — one is retryable, the other is not.
        return message.startsWith('BUDGET_EXCEEDED')
          ? { ok: false as const, code: 'BUDGET_EXCEEDED', message }
          : { ok: false as const, code: 'PROVIDER_UNAVAILABLE', message };
      }
    },
    releaseBudgetReservation: async ({ tenantId, id }: { tenantId: string; id: number }) => {
      await store.releaseBudgetReservation(id, tenantId as TenantId);
    },
    sweepExpiredReservations: () => store.sweepExpiredReservations(),
  };
}

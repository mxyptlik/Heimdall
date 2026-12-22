// Paid-test budget service (FE073). Wraps the store so callers reserve before a
// paid dispatch and settle after. A refused reservation is the only mechanism
// that stops spend; there is no per-run reset and no client-settable cap.
import type { BudgetCategory } from '../domain/budget.js';
import { fromScaledNanos, normalizeDecimal, toScaledNanos } from '../domain/budget.js';
import type { TestBudgetStore } from '../adapters/postgres.js';

export type BudgetErrorCode = 'FORBIDDEN' | 'INVALID_REQUEST' | 'BUDGET_EXCEEDED';

export type BudgetResult<T> =
  | { readonly ok: true; readonly value: T }
  | {
      readonly ok: false;
      readonly error: { code: BudgetErrorCode; message: string; retryable: boolean };
    };

export interface TestBudgetServiceDeps {
  readonly store: TestBudgetStore;
  readonly isOperator: (actorAccountId: string) => Promise<boolean> | boolean;
}

export interface TestBudgetService {
  status(): Promise<{
    capMinor: string;
    spentMinor: string;
    outstandingMinor: string;
    remainingMinor: string;
    currency: string;
  }>;
  /** Reserve before a paid call; a refusal must stop the dispatch. */
  reserve(input: {
    amountMinor: string;
    category: BudgetCategory;
    owner: string;
    detail?: string;
  }): Promise<BudgetResult<{ reservationId: string; remainingMinor: string }>>;
  settle(input: {
    reservationId: string;
    outcome: 'confirmed' | 'uncertain' | 'released';
    actualMinor?: string;
  }): Promise<BudgetResult<{ settled: true }>>;
  setCap(
    actorAccountId: string,
    newCapMinor: string,
    reason: string,
  ): Promise<BudgetResult<{ capMinor: string }>>;
}

export function createTestBudgetService(deps: TestBudgetServiceDeps): TestBudgetService {
  return {
    async status() {
      const spend = await deps.store.spend();
      // All values use the same exact-decimal helpers, so nothing is compared as
      // a float and the rendered form is consistent (2.00 -> 2).
      const cap = toScaledNanos(spend.capMinor) ?? 0n;
      const spent = toScaledNanos(spend.spentMinor) ?? 0n;
      const outstanding = toScaledNanos(spend.outstandingMinor) ?? 0n;
      const remaining = cap - spent - outstanding;
      return {
        capMinor: normalizeDecimal(spend.capMinor),
        spentMinor: normalizeDecimal(spend.spentMinor),
        outstandingMinor: normalizeDecimal(spend.outstandingMinor),
        remainingMinor: fromScaledNanos(remaining < 0n ? 0n : remaining),
        currency: spend.currency,
      };
    },

    async reserve(input) {
      const result = await deps.store.reserve(input);
      if (!result.ok) {
        return {
          ok: false,
          error: { code: 'BUDGET_EXCEEDED', message: result.reason, retryable: false },
        };
      }
      return {
        ok: true,
        value: { reservationId: result.reservationId, remainingMinor: result.remainingMinor },
      };
    },

    async settle(input) {
      await deps.store.settle(input);
      return { ok: true, value: { settled: true } };
    },

    async setCap(actorAccountId, newCapMinor, reason) {
      if (!(await deps.isOperator(actorAccountId))) {
        return {
          ok: false,
          error: {
            code: 'FORBIDDEN',
            message: 'platform operator authority is required',
            retryable: false,
          },
        };
      }
      if (reason.trim().length < 4) {
        return {
          ok: false,
          error: { code: 'INVALID_REQUEST', message: 'a reason is required', retryable: false },
        };
      }
      if (!/^\d+(\.\d+)?$/.test(newCapMinor)) {
        return {
          ok: false,
          error: {
            code: 'INVALID_REQUEST',
            message: 'cap must be a non-negative decimal',
            retryable: false,
          },
        };
      }
      await deps.store.setCap({ actor: actorAccountId, newCapMinor, reason: reason.trim() });
      return { ok: true, value: { capMinor: newCapMinor } };
    },
  };
}

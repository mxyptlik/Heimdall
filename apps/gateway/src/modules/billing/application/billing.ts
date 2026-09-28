// Mock-billing service (FE027). Authorization uses the FE005 matrix; every
// response declares demo mode and nothing here can mutate real caps.
import { can } from '../../identity/public.js';
import {
  DEMO_NOTICE,
  isNonNegativeDecimal,
  type DemoPayment,
  type DemoPlan,
  type DemoScenario,
} from '../domain/demo.js';
import type { DemoBillingStore } from '../adapters/postgres.js';

export type BillingErrorCode = 'FORBIDDEN' | 'INVALID_REQUEST' | 'NOT_FOUND';

export type BillingResult<T> =
  | { readonly ok: true; readonly value: T }
  | {
      readonly ok: false;
      readonly error: { code: BillingErrorCode; message: string; retryable: boolean };
    };

function fail<T>(code: BillingErrorCode, message: string): BillingResult<T> {
  return { ok: false, error: { code, message, retryable: false } };
}

const SCENARIOS: readonly DemoScenario[] = ['success', 'declined', 'pending', 'cancelled'];

export interface DemoPlanList {
  readonly plans: DemoPlan[];
  readonly notice: string;
}

export interface DemoPaymentList {
  readonly payments: DemoPayment[];
  readonly demoBalanceMinor: string;
  readonly currency: string;
  readonly notice: string;
}

export interface BillingServiceDeps {
  readonly store: DemoBillingStore;
  readonly getMembership: (
    workspaceId: string,
    accountId: string,
  ) => Promise<{ role: 'owner' | 'admin' | 'developer' | 'viewer'; status: string } | null>;
}

export interface BillingService {
  listPlans(actorAccountId: string, workspaceId: string): Promise<BillingResult<DemoPlanList>>;
  listPayments(
    actorAccountId: string,
    workspaceId: string,
  ): Promise<BillingResult<DemoPaymentList>>;
  checkout(
    actorAccountId: string,
    workspaceId: string,
    input: {
      planId?: string | null;
      topUpMinor?: string | null;
      currency: string;
      scenario: DemoScenario;
      idempotencyKey: string;
    },
  ): Promise<
    BillingResult<{
      payment: DemoPayment;
      demoBalanceMinor: string;
      currency: string;
      credited: boolean;
      notice: string;
    }>
  >;
}

export function createBillingService(deps: BillingServiceDeps): BillingService {
  async function membership(actorAccountId: string, workspaceId: string) {
    const found = await deps.getMembership(workspaceId, actorAccountId);
    if (!found || found.status !== 'active') {
      return fail<never>('FORBIDDEN', 'not a member of this workspace');
    }
    return { ok: true as const, value: found };
  }

  return {
    async listPlans(actorAccountId, workspaceId) {
      const member = await membership(actorAccountId, workspaceId);
      if (!member.ok) return member;
      if (!can(member.value.role, 'usage:read'))
        return fail('FORBIDDEN', 'role cannot view billing');
      return { ok: true, value: { plans: await deps.store.listPlans(), notice: DEMO_NOTICE } };
    },

    async listPayments(actorAccountId, workspaceId) {
      const member = await membership(actorAccountId, workspaceId);
      if (!member.ok) return member;
      if (!can(member.value.role, 'usage:read'))
        return fail('FORBIDDEN', 'role cannot view billing');
      const [payments, balance] = await Promise.all([
        deps.store.listPayments(workspaceId, 100),
        deps.store.getBalance(workspaceId),
      ]);
      return {
        ok: true,
        value: {
          payments,
          demoBalanceMinor: balance?.balanceMinor ?? '0',
          currency: balance?.currency ?? 'USD',
          notice: DEMO_NOTICE,
        },
      };
    },

    async checkout(actorAccountId, workspaceId, input) {
      const member = await membership(actorAccountId, workspaceId);
      if (!member.ok) return member;
      // Simulating a payment is a workspace-owner/admin action; developers and
      // viewers cannot move even the demo ledger.
      if (!can(member.value.role, 'billing:demo')) {
        return fail('FORBIDDEN', 'role cannot simulate payments');
      }
      if (!SCENARIOS.includes(input.scenario)) {
        return fail('INVALID_REQUEST', `scenario must be one of ${SCENARIOS.join(', ')}`);
      }
      if (input.idempotencyKey.trim().length === 0) {
        return fail('INVALID_REQUEST', 'idempotencyKey is required');
      }
      const topUp = input.topUpMinor ?? null;
      if (input.planId === undefined || input.planId === null) {
        if (topUp === null || !isNonNegativeDecimal(topUp)) {
          return fail('INVALID_REQUEST', 'a planId or a non-negative topUpMinor is required');
        }
      }
      const result = await deps.store.checkout({
        workspaceId,
        kind: input.planId ? 'subscription' : 'top-up',
        amountMinor: topUp ?? '0',
        currency: input.currency,
        scenario: input.scenario,
        planId: input.planId ?? null,
        idempotencyKey: input.idempotencyKey,
      });
      return {
        ok: true,
        value: {
          payment: result.payment,
          demoBalanceMinor: result.balanceMinor,
          currency: result.currency,
          credited: result.credited,
          notice: DEMO_NOTICE,
        },
      };
    },
  };
}

// FE024 usage aggregation and limit tests: bucket separation, unknown vs zero,
// mixed-currency refusal, funding separation and narrowing-only limits.
import { describe, expect, it, vi } from 'vitest';
import {
  createUsageService,
  type LimitRecord,
  type UsageEvidenceRow,
} from '../src/modules/invocation/application/usage.js';

const WS = 'ws_usage00000001';

function row(partial: Partial<UsageEvidenceRow>): UsageEvidenceRow {
  return {
    requestId: 'req_x',
    modelKey: 'cand_a',
    applicationKey: 'app_a',
    keyKey: 'pub_a',
    dayKey: '2026-09-25',
    funding: 'byok',
    currency: 'USD',
    inputTokens: 100,
    outputTokens: 50,
    estimatedMinor: '10',
    reservedMinor: '12',
    confirmedMinor: '9',
    uncertainMinor: null,
    classifierMinor: null,
    ...partial,
  };
}

const member = { role: 'owner' as const, status: 'active' };

function service(rows: UsageEvidenceRow[], limits: LimitRecord[] = []) {
  const updated: LimitRecord[] = [];
  return {
    updated,
    service: createUsageService({
      reader: { read: async () => rows },
      limits: {
        list: async () => limits,
        update: async (input) => {
          const found = limits.find((l) => l.limitId === input.limitId);
          if (!found) return null;
          const next: LimitRecord = {
            ...found,
            amountMinor: input.amountMinor === undefined ? found.amountMinor : input.amountMinor,
            enforced: input.enabled === undefined ? found.enforced : input.enabled,
          };
          updated.push(next);
          return next;
        },
      },
      getMembership: async () => member,
    }),
  };
}

describe('usage aggregation', () => {
  it('adds mixed fractional scales exactly without stripping their decimal points', async () => {
    const { service: svc } = service([
      row({ requestId: 'fraction-1', confirmedMinor: '0.001', estimatedMinor: '10.10' }),
      row({ requestId: 'fraction-2', confirmedMinor: '0.2', estimatedMinor: '0.009' }),
    ]);
    const result = await svc.summary('acc', WS, {});
    expect(result.ok).toBe(true);
    if (!result.ok) return;
    expect(result.value.lines[0]?.confirmedMinor).toBe('0.201');
    expect(result.value.lines[0]?.estimatedMinor).toBe('10.109');
    expect(result.value.byFunding.byok).toBe('0.201');
  });
  it('refuses malformed amount evidence rather than inventing a numeric total', async () => {
    const { service: svc } = service([row({ confirmedMinor: 'not-a-price' })]);
    const result = await svc.summary('acc', WS, {});
    expect(result.ok).toBe(false);
    if (!result.ok) expect(result.error.code).toBe('INVALID_REQUEST');
  });
  it('keeps estimated, reserved, confirmed and uncertain spend separate', async () => {
    const { service: svc } = service([
      row({ requestId: 'r1' }),
      row({
        requestId: 'r2',
        estimatedMinor: '5',
        reservedMinor: '6',
        confirmedMinor: null,
        uncertainMinor: '6',
      }),
    ]);
    const result = await svc.summary('acc', WS, {});
    expect(result.ok).toBe(true);
    if (!result.ok) return;
    const line = result.value.lines[0];
    expect(line?.requests).toBe(2);
    expect(line?.estimatedMinor).toBe('15');
    expect(line?.reservedMinor).toBe('18');
    expect(line?.confirmedMinor).toBe('9');
    expect(line?.uncertainMinor).toBe('6');
  });

  it('counts unknown-cost requests and never coerces them to zero', async () => {
    const { service: svc } = service([
      row({
        requestId: 'r1',
        estimatedMinor: null,
        reservedMinor: null,
        confirmedMinor: null,
        uncertainMinor: null,
      }),
    ]);
    const result = await svc.summary('acc', WS, {});
    if (!result.ok) return;
    expect(result.value.unknownCostRequests).toBe(1);
    expect(result.value.lines[0]?.confirmedMinor).toBeNull();
  });

  it('refuses to sum mixed currencies', async () => {
    const { service: svc } = service([row({ currency: 'USD' }), row({ currency: 'EUR' })]);
    const result = await svc.summary('acc', WS, {});
    expect(result.ok).toBe(false);
    if (result.ok) return;
    expect(result.error.code).toBe('INVALID_REQUEST');
    expect(result.error.message).toContain('mixed-currency');
  });

  it('separates classifier cost from completion funding', async () => {
    const { service: svc } = service([
      row({ requestId: 'r1', funding: 'byok', classifierMinor: '1' }),
      row({ requestId: 'r2', funding: 'platform', confirmedMinor: '4' }),
    ]);
    const result = await svc.summary('acc', WS, {});
    if (!result.ok) return;
    expect(result.value.byFunding.classifier).toBe('1');
    expect(result.value.byFunding.platform).toBe('4');
    expect(result.value.byFunding.byok).toBe('9');
  });

  it('groups by the requested dimension and rejects an inverted window', async () => {
    const { service: svc } = service([
      row({ requestId: 'r1', modelKey: 'cand_a' }),
      row({ requestId: 'r2', modelKey: 'cand_b' }),
    ]);
    const byModel = await svc.summary('acc', WS, { dimension: 'model' });
    if (!byModel.ok) return;
    expect(byModel.value.lines).toHaveLength(2);

    const inverted = await svc.summary('acc', WS, {
      from: new Date(Date.now() + 1000),
      to: new Date(),
    });
    expect(inverted.ok).toBe(false);
  });

  it('never shows a demo balance as a real cap', async () => {
    const { service: svc } = service([row({})]);
    const result = await svc.summary('acc', WS, {});
    if (!result.ok) return;
    expect(result.value.demoBalanceMinor).toBeNull();
    expect(result.value.demoNotice).toBeNull();
  });
});

describe('limits', () => {
  const base: LimitRecord = {
    limitId: 'lim_1',
    workspaceId: WS,
    kind: 'hard-cap',
    scope: 'workspace',
    scopeId: null,
    currency: 'USD',
    amountMinor: '2000',
    enforced: true,
  };

  it('allows narrowing and enabling/disabling', async () => {
    const { service: svc, updated } = service([], [base]);
    const narrowed = await svc.updateLimit('acc', WS, { limitId: 'lim_1', amountMinor: '500' });
    expect(narrowed.ok).toBe(true);
    expect(updated[0]?.amountMinor).toBe('500');
    const disabled = await svc.updateLimit('acc', WS, { limitId: 'lim_1', enabled: false });
    expect(disabled.ok && disabled.value.enforced === false).toBe(true);
  });

  it('refuses a widening change and an unknown limit', async () => {
    const { service: svc } = service([], [base]);
    const widened = await svc.updateLimit('acc', WS, { limitId: 'lim_1', amountMinor: '9999' });
    expect(widened.ok).toBe(false);
    if (!widened.ok) expect(widened.error.code).toBe('INVALID_REQUEST');
    const missing = await svc.updateLimit('acc', WS, { limitId: 'lim_none' });
    expect(missing.ok).toBe(false);
    if (!missing.ok) expect(missing.error.code).toBe('NOT_FOUND');
  });

  it('refuses a widening that only looks like a narrowing at a different scale', async () => {
    // Dot-stripping compares `10.00` as 1000 against `99` as 99, so a ten-fold
    // widening would be accepted. The canonical scaled parser compares values.
    const { service: svc, updated } = service([], [{ ...base, amountMinor: '10.00' }]);
    const widened = await svc.updateLimit('acc', WS, { limitId: 'lim_1', amountMinor: '99' });
    expect(widened.ok).toBe(false);
    if (!widened.ok) expect(widened.error.code).toBe('INVALID_REQUEST');
    expect(updated).toHaveLength(0);
  });

  it('refuses clearing the cap, which is a widening, but allows toggling enabled', async () => {
    const { service: svc } = service([], [base]);
    // `null` clears the ceiling entirely.
    const cleared = await svc.updateLimit('acc', WS, { limitId: 'lim_1', amountMinor: null });
    expect(cleared.ok).toBe(false);
    if (!cleared.ok) expect(cleared.error.code).toBe('INVALID_REQUEST');
    // `undefined` means "not supplied" and must leave the cap alone.
    const toggled = await svc.updateLimit('acc', WS, { limitId: 'lim_1', enabled: false });
    expect(toggled.ok).toBe(true);
  });

  it('denies a role without limits:write', async () => {
    const svc = createUsageService({
      reader: { read: async () => [] },
      limits: { list: async () => [base], update: async () => base },
      getMembership: async () => ({ role: 'viewer', status: 'active' }),
    });
    const denied = await svc.updateLimit('acc', WS, { limitId: 'lim_1', amountMinor: '100' });
    expect(denied.ok).toBe(false);
    if (!denied.ok) expect(denied.error.code).toBe('FORBIDDEN');
    const read = await svc.listLimits('acc', WS);
    expect(read.ok).toBe(true);
  });

  it('rejects a malformed amount', async () => {
    const { service: svc } = service([], [base]);
    const bad = await svc.updateLimit('acc', WS, { limitId: 'lim_1', amountMinor: '1e9' });
    expect(bad.ok).toBe(false);
  });
});

void vi;

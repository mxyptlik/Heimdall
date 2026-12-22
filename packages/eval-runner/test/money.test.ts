// Spend-math tests (T041). Hand-computed nanos expectations: binary floats
// never appear, and every expectation below was computed by hand.
import { describe, expect, it } from 'vitest';
import { addSpend, atOrAbove, divideTotals, renderTotals, spendForUsage } from '../src/money.js';
import type { PriceSchedule } from '@heimdall/contracts';

const USD_INPUT_1: PriceSchedule = {
  effectiveAt: '2026-09-24T00:00:00Z',
  input: { currency: 'USD', perMillionUnits: '1.00' },
  output: { currency: 'USD', perMillionUnits: '2.00' },
};

describe('spendForUsage', () => {
  it('prices input and output legs exactly', () => {
    // 1000 * $1/M = $0.001 (1,000,000 nanos) + 500 * $2/M = $0.001.
    const result = spendForUsage({ inputTokens: 1000, outputTokens: 500 }, USD_INPUT_1);
    expect(result).toEqual({ spend: { currency: 'USD', amount: '0.002' } });
  });

  it('rounds half away from zero at nanos precision', () => {
    // 3 tokens at $0.333333333/M = 999999999 raw nanos-units / 1e6 -> 999.999999 -> 1000.
    const result = spendForUsage(
      { inputTokens: 3, outputTokens: 0 },
      {
        effectiveAt: '2026-09-24T00:00:00Z',
        input: { currency: 'USD', perMillionUnits: '0.333333333' },
        output: { currency: 'USD', perMillionUnits: '0.00' },
      },
    );
    expect(result).toEqual({ spend: { currency: 'USD', amount: '0.000001' } });
  });

  it('prices reasoning only when the schedule covers it', () => {
    const reasoning = { inputTokens: 0, outputTokens: 0, reasoningTokens: 100 };
    expect(spendForUsage(reasoning, USD_INPUT_1).unknownReason).toBe('reasoning-usage-unpriced');
    const priced: PriceSchedule = {
      ...USD_INPUT_1,
      reasoning: { currency: 'USD', perMillionUnits: '0.50' },
    };
    // 100 * $0.50/M = $0.00005 (50,000 nanos).
    expect(spendForUsage(reasoning, priced)).toEqual({
      spend: { currency: 'USD', amount: '0.00005' },
    });
  });

  it('adds request charges in matching currency only', () => {
    const usage = {
      inputTokens: 0,
      outputTokens: 0,
      requestCharges: { currency: 'USD', amount: '0.01' },
    };
    expect(spendForUsage(usage, USD_INPUT_1)).toEqual({
      spend: { currency: 'USD', amount: '0.01' },
    });
    const mismatch = {
      inputTokens: 0,
      outputTokens: 0,
      requestCharges: { currency: 'EUR', amount: '0.01' },
    };
    expect(spendForUsage(mismatch, USD_INPUT_1).unknownReason).toBe(
      'request-charge-currency-mismatch',
    );
  });

  it('reports unknown instead of zero for every gap', () => {
    const usage = { inputTokens: 10, outputTokens: 10 };
    expect(spendForUsage(usage, undefined).unknownReason).toBe('no-price-schedule');
    const mixed: PriceSchedule = {
      ...USD_INPUT_1,
      output: { currency: 'EUR', perMillionUnits: '2.00' },
    };
    expect(spendForUsage(usage, mixed).unknownReason).toBe('mixed-currency-schedule');
    const malformed: PriceSchedule = {
      ...USD_INPUT_1,
      input: { currency: 'USD', perMillionUnits: 'abc' },
    };
    expect(spendForUsage(usage, malformed).unknownReason).toBe('malformed-price-rate');
  });
});

describe('totals', () => {
  it('sums per currency, renders sorted, and divides without dividing by zero', () => {
    const totals: Record<string, bigint> = {};
    expect(addSpend(totals, { spend: { currency: 'USD', amount: '0.002' } })).toEqual({
      unknown: false,
    });
    expect(addSpend(totals, {})).toEqual({ unknown: true });
    expect(addSpend(totals, { spend: { currency: 'USD', amount: '0.001' } })).toEqual({
      unknown: false,
    });
    expect(renderTotals(totals)).toEqual({ USD: '0.003' });
    expect(divideTotals(totals, 3)).toEqual({ USD: '0.001' });
    expect(divideTotals(totals, 0)).toEqual({});
    expect(divideTotals({}, 2)).toEqual({});
  });

  it('compares ceilings exactly', () => {
    expect(atOrAbove(2_000_000n, '0.002')).toBe(true);
    expect(atOrAbove(1_999_999n, '0.002')).toBe(false);
    expect(atOrAbove(0n, 'nope')).toBeUndefined();
  });
});

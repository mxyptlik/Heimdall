// The overspend allowance applied to a policy cap (W18 P1).
//
// A reservation is an upper bound and the settled cost is usually lower, so enforcing
// exactly the cap would refuse a tenant who still has real headroom. The allowance is what
// keeps the guard from being tighter than the policy it enforces — and because it moves a
// spend ceiling, it is computed with integer arithmetic on the decimal string rather than
// with floats, which would silently round.
import { describe, expect, it } from 'vitest';
import { capWithOvershoot } from '../src/modules/invocation/application/price-bound.js';

describe('cap overshoot allowance', () => {
  it('allows twenty percent over the cap', () => {
    expect(Number(capWithOvershoot('10.00'))).toBeCloseTo(12, 10);
    expect(Number(capWithOvershoot('100.00'))).toBeCloseTo(120, 10);
    expect(Number(capWithOvershoot('0.50'))).toBeCloseTo(0.6, 10);
  });

  it('is exact for amounts a float would round', () => {
    // 0.1 * 1.2 is 0.12000000000000001 in binary floating point.
    expect(Number(capWithOvershoot('0.10'))).toBe(0.12);
    // A third of a minor unit, to prove the decimal place is added rather than truncated.
    expect(capWithOvershoot('0.01')).toBe('0.012');
    expect(capWithOvershoot('12345.67')).toBe('14814.804');
  });

  it('keeps whole amounts whole and never emits a bare fraction', () => {
    expect(capWithOvershoot('5')).toBe('6.0');
    expect(capWithOvershoot('0')).toBe('0.0');
    expect(capWithOvershoot('0.001')).toBe('0.0012');
    // No leading bare dot: Postgres accepts it, but a reader should not have to.
    expect(capWithOvershoot('0.01').startsWith('.')).toBe(false);
  });

  it('refuses anything that is not a plain decimal amount', () => {
    for (const bad of ['-1.00', 'abc', '1,5', '', '1.2.3', '1e3']) {
      expect(() => capWithOvershoot(bad), bad).toThrow(/not a decimal amount/);
    }
  });
});

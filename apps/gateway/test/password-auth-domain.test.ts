import { describe, expect, it } from 'vitest';
import {
  hashPassword,
  validatePassword,
  verifyPassword,
} from '../src/modules/identity/application/password-auth.js';

describe('password authentication primitives', () => {
  it('enforces a bounded password length', () => {
    expect(validatePassword('short')).toContain('12');
    expect(validatePassword('long-enough-password')).toBeUndefined();
    expect(validatePassword('x'.repeat(129))).toContain('128');
  });
  it('stores a salted scrypt digest and compares in constant time', async () => {
    const first = await hashPassword('a-long-test-password');
    const second = await hashPassword('a-long-test-password');
    expect(first).not.toBe(second);
    expect(first).not.toContain('a-long-test-password');
    expect(await verifyPassword('a-long-test-password', first)).toBe(true);
    expect(await verifyPassword('wrong-password', first)).toBe(false);
    expect(await verifyPassword('password', 'malformed')).toBe(false);
  }, 15000);
});

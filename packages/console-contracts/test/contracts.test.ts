import { describe, expect, it } from 'vitest';
import {
  CONSOLE_OPERATION_IDS,
  httpStatusForConsoleError,
  makeConsoleError,
  validationErrors,
  validatorFor,
} from '../src/index.js';
import type { SessionContext } from '../src/index.js';
import type { ConsoleErrorCode } from '../src/index.js';

const session: SessionContext = {
  accountId: 'acc_0000000001',
  email: 'dev@example.com',
  emailVerified: true,
  principalKind: 'human',
  workspaces: [{ workspaceId: 'ws_0000000001', name: 'Acme', role: 'owner' }],
  expiresAt: '2026-09-25T12:00:00Z',
  csrfToken: 'csrf-0123456789abcdef',
  displayName: 'Dev',
};

describe('console contracts', () => {
  it('validates a session context and rejects unknown properties', () => {
    expect(validationErrors('sessionContext', session)).toEqual([]);
    const withExtra = { ...session, isAdmin: true };
    expect(validatorFor('sessionContext')(withExtra)).toBe(false);
  });

  it('rejects an unknown membership role (no privilege escalation by string)', () => {
    const bad = {
      ...session,
      workspaces: [{ workspaceId: 'ws_0000000001', name: 'Acme', role: 'superadmin' }],
    };
    expect(validatorFor('sessionContext')(bad)).toBe(false);
  });

  it('requires a one-time secret on issuance and never on the key metadata', () => {
    const issued = {
      key: {
        keyId: 'key_0000000001',
        publicId: 'pub_0000000001',
        prefix: 'hk_live_',
        name: 'default',
        workspaceId: 'ws_0000000001',
        createdAt: '2026-09-25T12:00:00Z',
        status: 'active',
      },
      secret: 'hk_live_0123456789abcdef',
    };
    expect(validationErrors('apiKeyIssued', issued)).toEqual([]);
    const leaked = { ...issued.key, secret: 'hk_live_0123456789abcdef' };
    expect(validatorFor('apiKey')(leaked)).toBe(false);
  });

  it('refuses a provider secret on the connection read shape', () => {
    const read = {
      connectionId: 'con_0000000001',
      workspaceId: 'ws_0000000001',
      provider: 'openrouter',
      label: 'OpenRouter',
      models: ['openai/gpt-x'],
      status: 'ready',
      fundingMode: 'byok',
      secretVersion: 1,
      createdAt: '2026-09-25T12:00:00Z',
    };
    expect(validationErrors('connection', read)).toEqual([]);
    expect(validatorFor('connection')({ ...read, secret: 'sk-secret' })).toBe(false);
  });

  it('maps every console error code to a status and marks the right ones retryable', () => {
    const codes: ConsoleErrorCode[] = [
      'UNAUTHENTICATED',
      'SESSION_EXPIRED',
      'FORBIDDEN',
      'NOT_FOUND',
      'INVALID_REQUEST',
      'CONFLICT',
      'STALE_REVISION',
      'GONE',
      'RATE_LIMITED',
      'POLICY_WIDENING_DENIED',
      'ENDPOINT_REJECTED',
      'SECRET_WRITE_ONLY',
      'DEMO_MODE_ONLY',
      'CATALOG_UNAVAILABLE',
      'PROVIDER_UNAVAILABLE',
      'INTERNAL',
    ];
    for (const code of codes) {
      expect(httpStatusForConsoleError(code)).toBeGreaterThanOrEqual(400);
      const body = makeConsoleError(code, 'x', 'req_1');
      expect(body.error.retryable).toBe(
        code === 'RATE_LIMITED' ||
          code === 'CATALOG_UNAVAILABLE' ||
          code === 'PROVIDER_UNAVAILABLE' ||
          code === 'INTERNAL',
      );
      expect(body.error.requestId).toBe('req_1');
    }
    expect(httpStatusForConsoleError('POLICY_WIDENING_DENIED')).toBe(422);
    expect(httpStatusForConsoleError('ENDPOINT_REJECTED')).toBe(422);
  });

  it('exposes stable operation ids including the mock-billing sandbox', () => {
    expect(CONSOLE_OPERATION_IDS).toContain('createKey');
    expect(CONSOLE_OPERATION_IDS).toContain('publishPolicy');
    expect(CONSOLE_OPERATION_IDS).toContain('demoCheckout');
    expect(CONSOLE_OPERATION_IDS.length).toBeGreaterThan(30);
  });

  it('gives the demo checkout no field that could move real money or widen caps', () => {
    const req = {
      currency: 'USD',
      scenario: 'success',
      idempotencyKey: 'demo-1',
      topUpMinor: '500',
    };
    expect(validationErrors('demoCheckoutRequest', req)).toEqual([]);
    expect(validatorFor('demoCheckoutRequest')({ ...req, hardCap: '9999' })).toBe(false);
    expect(validatorFor('demoCheckoutRequest')({ ...req, cardNumber: '4242' })).toBe(false);
  });
});

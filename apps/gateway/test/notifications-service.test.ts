// FE051: transactional email. The tests cover the properties that matter: a deep
// link is validated as a credential hand-off, interpolated values cannot inject
// HTML, no template repeats a secret, a duplicate delivery is a no-op, and until a
// sender/provider is configured nothing is claimed as sent.
import { describe, expect, it } from 'vitest';
import {
  createLocalMailSink,
  createNotificationService,
  deliveryConfigured,
  isSafeDeepLink,
  renderMessage,
} from '../src/modules/notifications/public.js';

const ORIGINS = ['https://console.example.test'];

function configured(adapter = createLocalMailSink()) {
  return {
    adapter,
    service: createNotificationService({
      adapter,
      sender: 'notifications@example.test',
      provider: 'smtp',
      allowedOrigins: ORIGINS,
    }),
  };
}

describe('transactional email (FE051)', () => {
  it('accepts an https origin and a same-site path but rejects a protocol-relative or foreign link', () => {
    expect(isSafeDeepLink('https://console.example.test/invite?t=x', ORIGINS)).toBe(true);
    expect(isSafeDeepLink('/console/support/tkt_1', ORIGINS)).toBe(true);
    // A protocol-relative link is an open redirect and must be refused.
    expect(isSafeDeepLink('//evil.example/invite', ORIGINS)).toBe(false);
    expect(isSafeDeepLink('http://console.example.test/invite', ORIGINS)).toBe(false);
    expect(isSafeDeepLink('https://evil.example/invite', ORIGINS)).toBe(false);
    expect(isSafeDeepLink('javascript:alert(1)', ORIGINS)).toBe(false);
  });

  it('escapes interpolated values so a workspace name cannot inject HTML', () => {
    const message = renderMessage(
      'invitation',
      {
        workspaceName: '<script>alert(1)</script>',
        deepLink: 'https://console.example.test/invite?t=x',
      },
      'user@example.test',
    );
    expect(message.html).not.toContain('<script>');
    expect(message.html).toContain('&lt;script&gt;');
    // The plain-text body keeps the literal characters, which is correct for text.
    expect(message.text).toContain('<script>');
  });

  it('renders both a plain-text and an HTML body for every template', () => {
    for (const template of [
      'invitation',
      'key_rotated',
      'connection_security',
      'support_reply',
    ] as const) {
      const message = renderMessage(
        template,
        {
          workspaceName: 'Labs',
          deepLink: 'https://console.example.test/x',
          actorEmail: 'a@b.test',
        },
        'user@example.test',
      );
      expect(message.text.length, template).toBeGreaterThan(20);
      expect(message.html.length, template).toBeGreaterThan(20);
      expect(message.subject.length, template).toBeGreaterThan(5);
    }
  });

  it('never repeats a secret value in a rendered message', () => {
    const message = renderMessage(
      'key_rotated',
      {
        workspaceName: 'Labs',
        deepLink: 'https://console.example.test/keys',
        actorEmail: 'a@b.test',
      },
      'user@example.test',
    );
    const serialized = message.text + message.html;
    expect(serialized).not.toMatch(/hmk_[A-Za-z0-9]{6,}/);
    expect(serialized).not.toMatch(/Bearer\s+\S+/);
  });

  it('refuses to send until a sender and provider are configured', async () => {
    const adapter = createLocalMailSink();
    const service = createNotificationService({
      adapter,
      allowedOrigins: ORIGINS,
    });
    expect(service.ready()).toBe(false);
    const result = await service.send('invitation', 'user@example.test', {
      workspaceName: 'Labs',
      deepLink: 'https://console.example.test/invite?t=x',
    });
    expect(result.ok).toBe(false);
    if (result.ok) return;
    expect(result.error.code).toBe('NOT_CONFIGURED');
    // Nothing reached the adapter.
    expect(adapter.messages).toHaveLength(0);
    expect(deliveryConfigured({ sender: undefined, provider: 'smtp' })).toBe(false);
  });

  it('sends when configured and treats a duplicate delivery as a no-op', async () => {
    const { adapter, service } = configured();
    const context = { workspaceName: 'Labs', deepLink: 'https://console.example.test/invite?t=x' };
    const first = await service.send('invitation', 'user@example.test', context);
    expect(first.ok).toBe(true);
    if (!first.ok) return;
    expect(first.value.delivered).toBe(true);

    const second = await service.send('invitation', 'user@example.test', context);
    expect(second.ok).toBe(true);
    if (!second.ok) return;
    expect(second.value.deduplicated).toBe(true);
    // One message only: a retry cannot double-send an invitation.
    expect(adapter.messages).toHaveLength(1);
  });

  it('refuses an unsafe deep link before rendering or sending', async () => {
    const { adapter, service } = configured();
    const result = await service.send('invitation', 'user@example.test', {
      workspaceName: 'Labs',
      deepLink: '//evil.example/invite',
    });
    expect(result.ok).toBe(false);
    expect(adapter.messages).toHaveLength(0);
  });

  it('marks the local sink as not production-ready', () => {
    const sink = createLocalMailSink();
    expect(sink.isProductionReady).toBe(false);
  });
});

// Notification delivery service (FE051). It renders and dispatches through the
// configured adapter, deduplicating by key so a retry cannot double-send. When no
// authorized delivery path is configured it refuses rather than pretending to
// have sent, and the local sink is never treated as production-ready.
import {
  deliveryConfigured,
  isEmailTemplate,
  isSafeDeepLink,
  renderMessage,
  type DeliveryAdapter,
  type EmailTemplate,
  type TemplateContext,
} from '../domain/email.js';

export type NotificationErrorCode = 'INVALID_REQUEST' | 'NOT_CONFIGURED';

export type NotificationResult<T> =
  | { readonly ok: true; readonly value: T }
  | {
      readonly ok: false;
      readonly error: { code: NotificationErrorCode; message: string; retryable: boolean };
    };

export interface NotificationServiceDeps {
  readonly adapter: DeliveryAdapter;
  /** Configured sender and provider; absent means delivery is not available. */
  readonly sender?: string | undefined;
  readonly provider?: string | undefined;
  readonly allowedOrigins: readonly string[];
  readonly seenDedupeKeys?: Set<string>;
}

export interface NotificationService {
  send(
    template: string,
    to: string,
    context: TemplateContext,
  ): Promise<NotificationResult<{ delivered: boolean; deduplicated: boolean }>>;
  ready(): boolean;
}

export function createNotificationService(deps: NotificationServiceDeps): NotificationService {
  const seen = deps.seenDedupeKeys ?? new Set<string>();

  return {
    ready() {
      return deliveryConfigured({ sender: deps.sender, provider: deps.provider });
    },

    async send(template, to, context) {
      if (!isEmailTemplate(template)) {
        return {
          ok: false,
          error: { code: 'INVALID_REQUEST', message: 'unknown template', retryable: false },
        };
      }
      if (to.trim().length === 0 || !to.includes('@')) {
        return {
          ok: false,
          error: {
            code: 'INVALID_REQUEST',
            message: 'a valid recipient is required',
            retryable: false,
          },
        };
      }
      // A deep link is a credential hand-off for an invitation, so an unsafe one
      // is refused before anything is rendered or sent.
      if (!isSafeDeepLink(context.deepLink, deps.allowedOrigins)) {
        return {
          ok: false,
          error: {
            code: 'INVALID_REQUEST',
            message: 'deep link is not an allowed https origin or same-site path',
            retryable: false,
          },
        };
      }
      if (!this.ready()) {
        return {
          ok: false,
          error: {
            code: 'NOT_CONFIGURED',
            message: 'no authorized sender/provider is configured; nothing was sent',
            retryable: false,
          },
        };
      }
      const message = renderMessage(template as EmailTemplate, context, to);
      if (seen.has(message.dedupeKey)) {
        // A duplicate delivery is a no-op, not a second message.
        return { ok: true, value: { delivered: false, deduplicated: true } };
      }
      await deps.adapter.send(message);
      seen.add(message.dedupeKey);
      return { ok: true, value: { delivered: true, deduplicated: false } };
    },
  };
}

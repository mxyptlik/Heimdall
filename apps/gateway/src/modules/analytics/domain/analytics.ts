// Product analytics domain (FE059). Privacy-conscious by construction: a small
// closed allowlist of events, a redaction filter that strips user content, and a
// hard rule that a mock payment is never counted as revenue. There is no third
// party and no vendor identifier: a disabled or consent-denied workspace records
// nothing at all.

export const ANALYTICS_EVENTS = [
  'docs.viewed',
  'signup.started',
  'signup.completed',
  'workspace.created',
  'application.created',
  'policy.published',
  'key.issued',
  'connection.created',
  'request.observed',
  'request.completed',
  'request.refused',
  'support.ticket_created',
  'billing.demo_checkout_started',
  'billing.demo_checkout_completed',
  'onboarding.step_completed',
  'onboarding.completed',
] as const;

export type AnalyticsEvent = (typeof ANALYTICS_EVENTS)[number];

export function isAnalyticsEvent(value: unknown): value is AnalyticsEvent {
  return ANALYTICS_EVENTS.includes(value as AnalyticsEvent);
}

/**
 * Fields an event may carry. Anything outside this set is dropped, and the
 * redaction below additionally removes content-bearing values even when the key
 * looks safe. This is what keeps prompts, outputs and credentials out of the
 * funnel.
 */
const ALLOWED_FIELDS = [
  'step',
  'category',
  'profile',
  'environment',
  'status',
  'reasonCode',
  'candidateId',
  'workspaceId',
  'applicationId',
  'planId',
  'source',
] as const;

export type AllowedField = (typeof ALLOWED_FIELDS)[number];

const FORBIDDEN_FIELD_HINTS = [
  'prompt',
  'completion',
  'content',
  'body',
  'message',
  'email',
  'secret',
  'token',
  'key',
  'password',
  'authorization',
  'schema',
];

export function isForbiddenField(key: string): boolean {
  const lowered = key.toLowerCase();
  return FORBIDDEN_FIELD_HINTS.some((hint) => lowered.includes(hint));
}

/**
 * Reduce a raw properties object to what may be recorded: only allowlisted keys
 * whose values are short scalars, never a forbidden hint. Everything else is
 * discarded rather than truncated, so no partial prompt can leak.
 */
export function sanitizeProperties(input: unknown): Record<string, string | number | boolean> {
  if (input === null || typeof input !== 'object' || Array.isArray(input)) return {};
  const out: Record<string, string | number | boolean> = {};
  for (const [key, value] of Object.entries(input as Record<string, unknown>)) {
    if (!(ALLOWED_FIELDS as readonly string[]).includes(key)) continue;
    if (isForbiddenField(key)) continue;
    if (typeof value === 'string') {
      if (value.length > 120) continue;
      out[key] = value;
    } else if (typeof value === 'number' || typeof value === 'boolean') {
      out[key] = value;
    }
  }
  return out;
}

/**
 * Revenue is only ever real revenue. A demonstration payment must never be
 * counted, and this predicate is the single decision point.
 */
export function countsAsRevenue(
  event: AnalyticsEvent,
  properties: Record<string, unknown>,
): boolean {
  if (event.startsWith('billing.demo_')) return false;
  return properties['real'] === true;
}

export type AnalyticsDestination = 'first-party' | 'operator';

export interface AnalyticsConfig {
  /** Recording requires an explicit enable; absence means nothing is recorded. */
  readonly enabled: boolean;
  readonly destination: AnalyticsDestination;
  /** A workspace may decline; a denied workspace records nothing. */
  readonly consented: boolean;
}

export function shouldRecord(config: AnalyticsConfig): boolean {
  // No third party may be selected silently, and denied consent records nothing.
  return config.enabled && config.consented;
}

// Aggregate job (T033). Computes offline quality/cost summaries from
// outcome_events. Missing outcomes are not successes. Reported vs verified
// are distinguished. Versioned, never auto-promotes to catalog.

import type { OutcomeFeedback, AggregateSummary } from '../domain/outcome.js';

export interface AggregateStore {
  findLatest(): Promise<AggregateSummary | null>;
  save(summary: AggregateSummary): Promise<void>;
}

export function computeAggregate(
  feedbacks: OutcomeFeedback[],
  expectedTotal: number,
  version: string,
): AggregateSummary {
  const total = feedbacks.length;
  const succeeded = feedbacks.filter(
    (f) =>
      f.label === 'tests_passed' ||
      f.label === 'typecheck_passed' ||
      f.label === 'lint_passed' ||
      f.label === 'patch_accepted' ||
      f.label === 'completed',
  ).length;
  const failed = feedbacks.filter(
    (f) =>
      f.label === 'tests_failed' ||
      f.label === 'typecheck_failed' ||
      f.label === 'lint_failed' ||
      f.label === 'patch_rejected' ||
      f.label === 'failed',
  ).length;
  const missing = Math.max(0, expectedTotal - total);
  const consented = feedbacks.filter((f) => f.consent).length;
  const byLabel: Record<string, number> = {};
  for (const f of feedbacks) byLabel[f.label] = (byLabel[f.label] ?? 0) + 1;
  // Reported vs verified: payload.verified true means verified, else reported
  const verified = feedbacks.filter((f) => f.payload['verified'] === true).length;
  const reported = total - verified;

  return {
    version,
    total,
    succeeded,
    failed,
    missing,
    consented,
    byLabel,
    reportedVsVerified: { reported, verified },
    computedAt: new Date().toISOString(),
  };
}

export async function runAggregate(
  store: AggregateStore,
  feedbacks: OutcomeFeedback[],
  expectedTotal: number,
  version: string,
): Promise<AggregateSummary> {
  const summary = computeAggregate(feedbacks, expectedTotal, version);
  await store.save(summary);
  return summary;
}

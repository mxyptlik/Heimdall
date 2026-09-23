// Caller-coordinated recovery for the DSH connector (T039). Integrates
// next-ranked fallback with `agent/request-error` and the established
// preparation flow. One shared attempt sequence per session: the connector
// advances through the prepared ranked fallbacks, records every attempt, and
// never multiplies retries.
//
// Ownership rule (prevents duplicated paid attempts): when the connector
// advances to a fallback it returns `{kind:'retry'}` WITHOUT calling next(),
// so downstream owners (dsh-llm-retry, compaction) never see the failure. When
// it cannot advance — committed prefix, cancellation, exhausted fallbacks,
// duplicate delivery, unknown decision — it delegates via next() and never
// retries. A post-content failure therefore never restarts the answer
// transparently: the delivered prefix stays logged and execution cannot run
// twice from duplicated stream recovery.

import type { PreparedDecision } from './heimdall-adapter.js';

export interface AttemptRecord {
  readonly candidateId: string;
  readonly turn: number;
  readonly step: number;
  readonly outcome: 'failed' | 'interrupted' | 'completed';
}

export interface RequestErrorPayload {
  readonly turn: number;
  readonly step: number;
  readonly provider: string;
  readonly failure: { readonly code: string; readonly message: string };
  readonly signal: AbortSignal;
}

export type RecoveryAction = { readonly kind: 'retry' } | undefined;

/** Failure codes that mean the caller went away: never retry those.
 *
 * ABORTED is the harness canonical abort (aborted turn signal or adapter
 * abort finish); CANCELLED is the gateway abort surfacing through the adapter
 * with its code preserved. TIMEOUT is deliberately absent: llm-retry treats
 * it as a retryable transient, and a timed-out pre-content attempt is safe to
 * advance to a fallback.
 */
const CANCELLATION_CODES = new Set(['ABORTED', 'CANCELLED']);

/**
 * Failure codes owned by other request-error listeners: never advance past
 * them. CONTEXT_WINDOW_EXCEEDED belongs to compaction-basic (pruning changes
 * the input size the prepared ranking was computed for); IMAGE_OFFLOAD_REQUIRED
 * belongs to the image-offload plugin (offload appends an event the fallback
 * would otherwise never see). Delegating leaves their budgets intact.
 */
const DELEGATED_CODES = new Set(['CONTEXT_WINDOW_EXCEEDED', 'IMAGE_OFFLOAD_REQUIRED']);

/**
 * Per-session recovery state: attempt log, duplicate-delivery guard, and
 * commit flags set by the adapter's first-content signal. One sequence is
 * shared by gateway, provider, SDK, and harness retries — the tracker is the
 * single place that decides whether this failure may advance.
 */
export class RecoveryTracker {
  private readonly attempts = new Map<string, AttemptRecord[]>();
  private readonly handledSteps = new Map<string, Set<string>>();
  private readonly committed = new Set<string>();

  /** Record that the current attempt for a session delivered content. */
  noteCommitted(sessionKey: string): void {
    this.committed.add(sessionKey);
  }

  /** Consume the commit flag for one recovery decision (one-shot per attempt). */
  takeCommitted(sessionKey: string): boolean {
    const was = this.committed.has(sessionKey);
    this.committed.delete(sessionKey);
    return was;
  }

  /**
   * Clear a stale commit flag at the next request. A committed turn that
   * succeeds never reaches request-error, so its flag would otherwise poison
   * a later turn's pre-content failure into a false post-commit delegation.
   * Called from the agent/request seam, which always runs before the stream
   * that sets the flag for the current turn.
   */
  clearCommitted(sessionKey: string): void {
    this.committed.delete(sessionKey);
  }

  recordAttempt(sessionKey: string, attempt: AttemptRecord): void {
    const log = this.attempts.get(sessionKey) ?? [];
    log.push(attempt);
    this.attempts.set(sessionKey, log);
  }

  /** Full attempt history for one session; totals every attempt. */
  attemptLog(sessionKey: string): readonly AttemptRecord[] {
    return [...(this.attempts.get(sessionKey) ?? [])];
  }

  attemptsUsed(sessionKey: string): number {
    return this.attempts.get(sessionKey)?.length ?? 0;
  }

  markStepHandled(sessionKey: string, turn: number, step: number): void {
    let steps = this.handledSteps.get(sessionKey);
    if (!steps) {
      steps = new Set<string>();
      this.handledSteps.set(sessionKey, steps);
    }
    steps.add(`${turn}/${step}`);
  }

  isStepHandled(sessionKey: string, turn: number, step: number): boolean {
    return this.handledSteps.get(sessionKey)?.has(`${turn}/${step}`) ?? false;
  }
}

export interface RecoveryDeps {
  readonly providerRoute: string;
  readonly getSessionKey: (agentId: string) => string;
  readonly currentDecision: (sessionKey: string) => PreparedDecision | undefined;
  readonly advanceDecision: (sessionKey: string, candidateId: string) => void;
  readonly tracker: RecoveryTracker;
}

/**
 * Handle one `agent/request-error` waterfall call. Returns `{kind:'retry'}`
 * only when advancing to a logged next-eligible fallback; every other path
 * delegates via next() so exactly one owner retries each failure.
 */
export async function handleRequestError(
  agentId: string,
  payload: RequestErrorPayload,
  next: () => Promise<RecoveryAction>,
  deps: RecoveryDeps,
): Promise<RecoveryAction> {
  const sessionKey = deps.getSessionKey(agentId);

  // Cancellation is faithful and terminal: never retry a caller that went away.
  if (payload.signal.aborted || CANCELLATION_CODES.has(payload.failure.code)) {
    return next();
  }
  // Failures owned by sibling listeners: leave their state and budgets alone.
  if (DELEGATED_CODES.has(payload.failure.code)) {
    return next();
  }
  // Duplicate delivery of the same failed step must not advance twice.
  if (deps.tracker.isStepHandled(sessionKey, payload.turn, payload.step)) {
    return next();
  }
  const decision = deps.currentDecision(sessionKey);
  if (!decision) return next();

  const committed = deps.tracker.takeCommitted(sessionKey);
  if (committed) {
    // Post-content failure: the prefix stays logged as the attempt. Never
    // restart the answer transparently, so tool calls cannot execute twice.
    deps.tracker.recordAttempt(sessionKey, {
      candidateId: decision.candidateId,
      turn: payload.turn,
      step: payload.step,
      outcome: 'interrupted',
    });
    deps.tracker.markStepHandled(sessionKey, payload.turn, payload.step);
    return next();
  }

  const attempted = new Set(
    deps.tracker.attemptLog(sessionKey).map((attempt) => attempt.candidateId),
  );
  attempted.add(decision.candidateId);
  const remaining = decision.fallbacks.filter((candidate) => !attempted.has(candidate));
  // Bound the sequence: at most one attempt per ranked candidate.
  const maxAttempts = 1 + decision.fallbacks.length;
  if (remaining.length === 0 || deps.tracker.attemptsUsed(sessionKey) >= maxAttempts) {
    deps.tracker.recordAttempt(sessionKey, {
      candidateId: decision.candidateId,
      turn: payload.turn,
      step: payload.step,
      outcome: 'failed',
    });
    deps.tracker.markStepHandled(sessionKey, payload.turn, payload.step);
    return next();
  }

  const nextCandidate = remaining[0] as string;
  deps.tracker.recordAttempt(sessionKey, {
    candidateId: decision.candidateId,
    turn: payload.turn,
    step: payload.step,
    outcome: 'failed',
  });
  deps.tracker.markStepHandled(sessionKey, payload.turn, payload.step);
  deps.advanceDecision(sessionKey, nextCandidate);
  // Own this recovery: do NOT call next(), so dsh-llm-retry and compaction
  // cannot retry the same failure a second time.
  return { kind: 'retry' };
}

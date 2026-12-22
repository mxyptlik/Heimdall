// Provider-neutral attempt state machine (T030). One bounded attempt
// sequence per route: revalidate fit, reserve spend, dispatch one attempt,
// normalize events, and enforce commitment. Same-model retries come first,
// then the next ranked eligible model — all inside one total deadline and
// budget, tracked by attempts and the threaded ledger. After caller-visible
// content commits, the answer is never spliced: failures become interruptions
// with the delivered prefix preserved. Two recovery modes share one budget
// and attempt accounting: internal (the gateway dispatches recovery itself)
// and caller-coordinated (recovery returns as a structured action for the
// connector to dispatch, preserving per-attempt attribution). Strict pins
// never silently switch: without fallback permission there is no next model.
import {
  isCommitEvent,
  isTerminalEvent,
  makeError,
  type ActualModel,
  type AttemptId,
  type CandidateId,
  type CapabilityResolution,
  type HeimdallError,
  type ModelPin,
  type Money,
  type PolicyRule,
  type RouteRequest,
  type StreamEvent,
  type ToolDefinition,
  type UsageRecord,
} from '@heimdall/contracts';
import { admitAttempt, reconcileReservation, type BudgetLedger } from '../domain/budget.js';
import { fitsCapacity } from '../../selection/public.js';

export interface CompletionRequest {
  readonly candidateId: CandidateId;
  readonly model: string;
  readonly messages: RouteRequest['messages'];
  readonly tools: ToolDefinition[];
  readonly maxOutputTokens?: number;
  readonly outputSchema?: object;
}

export interface ProviderResponse {
  readonly actual: ActualModel;
  readonly events: AsyncIterable<StreamEvent>;
}

export interface CompletionProvider {
  readonly id: string;
  invoke(request: CompletionRequest, opts: { signal: AbortSignal }): Promise<ProviderResponse>;
}

export interface RankedAttempt {
  readonly candidateId: CandidateId;
  readonly capability: CapabilityResolution;
  readonly model: string;
}

export interface CoordinatorInputs {
  readonly ranked: RankedAttempt[];
  readonly policy: PolicyRule;
  readonly tools: ToolDefinition[];
  readonly messages: RouteRequest['messages'];
  readonly tokenNeeds: {
    inputTokens: number;
    toolSchemaTokens: number;
    requiredOutputTokens: number;
  };
  readonly ledger: BudgetLedger;
  /** Admission upper bound per attempt. Undefined means unpriceable: skip. */
  readonly attemptCostBound: (candidateId: CandidateId) => Money | undefined;
  /** Price observed usage into confirmed spend. Absent means settle uncertain. */
  readonly priceUsage?: (usage: UsageRecord) => Money | undefined;
  readonly providers: Partial<Record<string, CompletionProvider>>;
  readonly maxAttempts: number;
  readonly maxSameModelRetries: number;
  readonly pin?: ModelPin;
  readonly mode: 'internal' | 'caller_coordinated';
  readonly deadlineAtMs: number;
  readonly now: () => number;
  readonly signal: AbortSignal;
  readonly attemptId: AttemptId;
  /** Real-time backstop per dispatch. Operator-tunable; calibrated in load benchmarks. */
  readonly invokeTimeoutMs?: number;
  readonly outputSchema?: object;
}

/** Default real-time stall bound per dispatch. Tests override it downward. */
export const DEFAULT_INVOKE_TIMEOUT_MS = 30000;

export interface CompletedResult {
  readonly status: 'completed';
  readonly candidateId: CandidateId;
  readonly actualModel: ActualModel;
  readonly events: StreamEvent[];
  readonly usage?: UsageRecord;
  readonly ledger: BudgetLedger;
  readonly attemptsUsed: number;
}

export interface InterruptedResult {
  readonly status: 'interrupted';
  readonly candidateId: CandidateId;
  readonly events: StreamEvent[];
  readonly reason: 'cancelled' | 'deadline_exceeded' | 'provider_error';
  readonly usage?: UsageRecord;
  readonly ledger: BudgetLedger;
  readonly attemptsUsed: number;
}

export interface FailedResult {
  readonly status: 'failed';
  readonly error: HeimdallError;
  readonly ledger: BudgetLedger;
  readonly attemptsUsed: number;
}

export interface RecoveryAction {
  readonly kind: 'fallback_next';
  readonly candidateId: CandidateId;
  readonly error: HeimdallError;
}

export interface RecoverResult {
  readonly status: 'recover';
  readonly action: RecoveryAction;
  readonly ledger: BudgetLedger;
  readonly attemptsUsed: number;
}

export type CoordinatorResult = CompletedResult | InterruptedResult | FailedResult | RecoverResult;

function policyAdmits(policy: PolicyRule, candidateId: CandidateId): boolean {
  if (policy.allowlist.length > 0 && !policy.allowlist.includes(candidateId)) return false;
  if ((policy.deniedCandidates ?? []).includes(candidateId)) return false;
  return true;
}

function errorOf(code: HeimdallError['code'], message: string, retryable: boolean): HeimdallError {
  return { ...makeError(code, message), retryable };
}

/**
 * Invoke the ranked order within one deadline and budget. Deterministic
 * given the provider scripts, clock, and signal: no hidden retries exist in
 * this layer, so SDK, provider, and harness layers must not add their own.
 */
export async function invokeRoute(inputs: CoordinatorInputs): Promise<CoordinatorResult> {
  let ledger = inputs.ledger;
  let attemptsUsed = 0;

  const ranked =
    inputs.pin && !inputs.pin.allowFallback
      ? inputs.ranked.filter((r) => r.candidateId === inputs.pin?.candidate)
      : inputs.ranked;
  if (ranked.length === 0) {
    return {
      status: 'failed',
      error: makeError('POLICY_DENIED', 'strict pin leaves no eligible candidate'),
      ledger,
      attemptsUsed,
    };
  }

  const controller = new AbortController();
  const onCallerAbort = (): void => controller.abort();
  if (inputs.signal.aborted) controller.abort();
  else inputs.signal.addEventListener('abort', onCallerAbort, { once: true });
  try {
    if (inputs.now() >= inputs.deadlineAtMs) {
      return {
        status: 'failed',
        error: makeError('DEADLINE_EXCEEDED', 'deadline passed before dispatch'),
        ledger,
        attemptsUsed,
      };
    }

    let skippedBudget = false;
    let skippedPolicy = false;
    let skippedProvider = false;
    let lastFailure: HeimdallError | undefined;
    for (let index = 0; index < ranked.length; index += 1) {
      const entry = ranked[index];
      if (!entry) continue;
      if (!policyAdmits(inputs.policy, entry.candidateId)) {
        skippedPolicy = true;
        continue;
      }
      if (
        !fitsCapacity(
          entry.capability.capacity,
          inputs.tokenNeeds.inputTokens,
          inputs.tokenNeeds.toolSchemaTokens,
          inputs.tokenNeeds.requiredOutputTokens,
        )
      ) {
        skippedPolicy = true;
        continue;
      }
      if (!inputs.providers[entry.candidateId]) {
        skippedProvider = true;
        continue;
      }
      const bound = inputs.attemptCostBound(entry.candidateId);
      if (!bound) {
        skippedBudget = true;
        continue;
      }
      const outcome = await runAttempts(
        inputs,
        entry,
        bound,
        ledger,
        attemptsUsed,
        controller.signal,
      );
      ledger = outcome.ledger;
      attemptsUsed = outcome.attemptsUsed;
      if (outcome.result.status === 'completed' || outcome.result.status === 'interrupted') {
        return outcome.result;
      }
      // Failed: fatal failures (deadline, budget, attempt bound) stop the
      // sequence; anything else falls through to the next ranked candidate —
      // or returns a caller-coordinated recovery action naming the next
      // dispatchable candidate against the post-failure ledger.
      lastFailure = outcome.result.error;
      if (outcome.fatal) return outcome.result;
      if (inputs.mode === 'caller_coordinated' && outcome.fallbackEligible) {
        const next = findNextDispatchable(inputs, ranked, index + 1, ledger);
        if (next) {
          return {
            status: 'recover',
            action: { kind: 'fallback_next', candidateId: next, error: outcome.result.error },
            ledger,
            attemptsUsed,
          };
        }
      }
    }

    if (lastFailure) return { status: 'failed', error: lastFailure, ledger, attemptsUsed };
    if (skippedBudget && attemptsUsed === 0) {
      return {
        status: 'failed',
        error: makeError('BUDGET_EXCEEDED', 'no ranked candidate has a priceable attempt bound'),
        ledger,
        attemptsUsed,
      };
    }
    if (skippedProvider && attemptsUsed === 0) {
      return {
        status: 'failed',
        error: makeError('PROVIDER_UNAVAILABLE', 'no ranked candidate has a configured provider'),
        ledger,
        attemptsUsed,
      };
    }
    void skippedPolicy;
    return {
      status: 'failed',
      error: makeError('NO_ELIGIBLE_MODEL', 'no ranked candidate could be dispatched'),
      ledger,
      attemptsUsed,
    };
  } finally {
    inputs.signal.removeEventListener('abort', onCallerAbort);
  }
}

/**
 * First candidate at or after fromIndex that passes every dispatch-time
 * gate, including a speculative admission against the current ledger.
 * Pure: admission mutates nothing.
 */
function findNextDispatchable(
  inputs: CoordinatorInputs,
  ranked: RankedAttempt[],
  fromIndex: number,
  ledger: BudgetLedger,
): CandidateId | undefined {
  for (let index = fromIndex; index < ranked.length; index += 1) {
    const entry = ranked[index];
    if (!entry) continue;
    if (inputs.pin && !inputs.pin.allowFallback && entry.candidateId !== inputs.pin.candidate) {
      continue;
    }
    if (!policyAdmits(inputs.policy, entry.candidateId)) continue;
    if (
      !fitsCapacity(
        entry.capability.capacity,
        inputs.tokenNeeds.inputTokens,
        inputs.tokenNeeds.toolSchemaTokens,
        inputs.tokenNeeds.requiredOutputTokens,
      )
    ) {
      continue;
    }
    if (!inputs.providers[entry.candidateId]) continue;
    const bound = inputs.attemptCostBound(entry.candidateId);
    if (!bound) continue;
    const admission = admitAttempt(ledger, bound);
    if (!admission.ok) continue;
    return entry.candidateId;
  }
  return undefined;
}

interface AttemptOutcome {
  result: CompletedResult | InterruptedResult | FailedResult;
  ledger: BudgetLedger;
  attemptsUsed: number;
  /** True when the failure must not fall through to another candidate. */
  fatal: boolean;
  /** True when caller-coordinated mode may offer this failure as a recovery action. */
  fallbackEligible: boolean;
}

async function runAttempts(
  inputs: CoordinatorInputs,
  entry: RankedAttempt,
  bound: Money,
  ledger: BudgetLedger,
  attemptsUsed: number,
  signal: AbortSignal,
): Promise<AttemptOutcome> {
  let sameModelRetries = 0;
  let lastError: HeimdallError | undefined;
  for (;;) {
    if (signal.aborted) {
      return {
        result: {
          status: 'interrupted',
          candidateId: entry.candidateId,
          events: [],
          reason: 'cancelled',
          ledger,
          attemptsUsed,
        },
        ledger,
        attemptsUsed,
        fatal: false,
        fallbackEligible: false,
      };
    }
    if (inputs.now() >= inputs.deadlineAtMs) {
      return {
        result: {
          status: 'failed',
          error: makeError('DEADLINE_EXCEEDED', 'deadline passed'),
          ledger,
          attemptsUsed,
        },
        ledger,
        attemptsUsed,
        fatal: true,
        fallbackEligible: false,
      };
    }
    if (attemptsUsed >= inputs.maxAttempts) {
      return {
        result: {
          status: 'failed',
          error:
            lastError ??
            makeError('NO_ELIGIBLE_MODEL', 'attempt bound reached before any dispatch'),
          ledger,
          attemptsUsed,
        },
        ledger,
        attemptsUsed,
        fatal: true,
        fallbackEligible: false,
      };
    }
    const admission = admitAttempt(ledger, bound);
    if (!admission.ok) {
      // Unaffordable for this candidate: cheaper ranked fallbacks may still
      // fit the same pool, so this is not fatal to the sequence.
      return {
        result: { status: 'failed', error: admission.error, ledger, attemptsUsed },
        ledger,
        attemptsUsed,
        fatal: false,
        fallbackEligible: false,
      };
    }
    ledger = admission.value;
    attemptsUsed += 1;

    const attempt = await dispatchOnce(inputs, entry, bound, ledger, signal);
    ledger = attempt.ledger;
    if (attempt.kind === 'completed') {
      if (!attempt.actualModel) {
        const error = errorOf(
          'PROVIDER_PROTOCOL_ERROR',
          'provider omitted actual model identity',
          false,
        );
        return {
          result: { status: 'failed', error, ledger, attemptsUsed },
          ledger,
          attemptsUsed,
          fatal: false,
          fallbackEligible: inputs.mode === 'caller_coordinated',
        };
      }
      const completed: CompletedResult = {
        status: 'completed',
        candidateId: attempt.candidateId,
        actualModel: attempt.actualModel,
        events: attempt.events,
        ledger,
        attemptsUsed,
        ...(attempt.usage === undefined ? {} : { usage: attempt.usage }),
      };
      return { result: completed, ledger, attemptsUsed, fatal: false, fallbackEligible: false };
    }
    if (attempt.kind === 'interrupted') {
      const interrupted: InterruptedResult = {
        status: 'interrupted',
        candidateId: attempt.candidateId,
        events: attempt.events,
        reason: attempt.interruptReason,
        ledger,
        attemptsUsed,
        ...(attempt.usage === undefined ? {} : { usage: attempt.usage }),
      };
      return { result: interrupted, ledger, attemptsUsed, fatal: false, fallbackEligible: false };
    }
    lastError = attempt.error;
    // Pre-commit failure: same-model retry first (both modes: attribution is
    // unchanged), then ranked fallback.
    if (attempt.error.retryable && sameModelRetries < inputs.maxSameModelRetries) {
      sameModelRetries += 1;
      continue;
    }
    return {
      result: { status: 'failed', error: attempt.error, ledger, attemptsUsed },
      ledger,
      attemptsUsed,
      fatal: false,
      fallbackEligible: inputs.mode === 'caller_coordinated',
    };
  }
}

type DispatchOutcome =
  | {
      kind: 'completed';
      candidateId: CandidateId;
      actualModel: ActualModel | undefined;
      events: StreamEvent[];
      usage: UsageRecord | undefined;
      ledger: BudgetLedger;
    }
  | {
      kind: 'interrupted';
      candidateId: CandidateId;
      actualModel: ActualModel | undefined;
      events: StreamEvent[];
      usage: UsageRecord | undefined;
      interruptReason: 'cancelled' | 'deadline_exceeded' | 'provider_error';
      ledger: BudgetLedger;
    }
  | {
      kind: 'failed';
      candidateId: CandidateId;
      events: StreamEvent[];
      error: HeimdallError;
      ledger: BudgetLedger;
    };

async function dispatchOnce(
  inputs: CoordinatorInputs,
  entry: RankedAttempt,
  held: Money,
  ledger: BudgetLedger,
  signal: AbortSignal,
): Promise<DispatchOutcome> {
  // Linked signal: caller cancellation plus a real-time stall backstop. The
  // backstop bounds provider work that never yields (stalled invoke or
  // iterator); fake-clock deadlines bound everything else. Always cleaned up.
  const linked = new AbortController();
  const onCallerAbort = (): void => linked.abort(signal.reason);
  if (signal.aborted) linked.abort(signal.reason);
  else signal.addEventListener('abort', onCallerAbort, { once: true });
  const backstopMs = inputs.invokeTimeoutMs ?? DEFAULT_INVOKE_TIMEOUT_MS;
  const backstop = setTimeout(() => linked.abort(new Error('invoke stall bound')), backstopMs);
  const linkedSignal = linked.signal;
  try {
    return await dispatchWithSignal(inputs, entry, held, ledger, signal, linkedSignal);
  } finally {
    clearTimeout(backstop);
    signal.removeEventListener('abort', onCallerAbort);
  }
}

async function dispatchWithSignal(
  inputs: CoordinatorInputs,
  entry: RankedAttempt,
  held: Money,
  ledger: BudgetLedger,
  signal: AbortSignal,
  linkedSignal: AbortSignal,
): Promise<DispatchOutcome> {
  const provider = inputs.providers[entry.candidateId];
  if (!provider) {
    const settled = reconcileReservation(ledger, held, {
      certain: true,
      confirmed: { currency: held.currency, amount: '0' },
    });
    return {
      kind: 'failed',
      candidateId: entry.candidateId,
      events: [],
      error: errorOf('PROVIDER_UNAVAILABLE', `no provider for ${entry.candidateId}`, true),
      ledger: settled.ok ? settled.value : ledger,
    };
  }

  let response: { actual: ActualModel; events: AsyncIterable<StreamEvent> };
  try {
    response = await provider.invoke(
      {
        candidateId: entry.candidateId,
        model: entry.model,
        messages: inputs.messages,
        tools: inputs.tools,
        maxOutputTokens:
          inputs.tokenNeeds.requiredOutputTokens + entry.capability.capacity.outputReserveTokens,
        ...(inputs.outputSchema === undefined ? {} : { outputSchema: inputs.outputSchema }),
      },
      { signal: linkedSignal },
    );
  } catch {
    const settled = reconcileReservation(ledger, held, { certain: false });
    return {
      kind: 'failed',
      candidateId: entry.candidateId,
      events: [],
      error: errorOf('PROVIDER_UNAVAILABLE', 'provider dispatch threw before any event', true),
      ledger: settled.ok ? settled.value : ledger,
    };
  }

  const events: StreamEvent[] = [];
  let committed = false;
  let terminalError: HeimdallError | undefined;
  let usage: UsageRecord | undefined;
  let finished = false;
  let brokeEarly = false;
  let grammarError: HeimdallError | undefined;
  let hasTerminal = false;
  // Manual iteration raced against the linked signal: a provider that never
  // yields (and ignores abort) cannot hang the coordinator past the stall
  // bound. Providers MUST still settle promptly on abort; the race is the
  // backstop, not the contract.
  const iterator = response.events[Symbol.asyncIterator]();
  try {
    for (;;) {
      if (linkedSignal.aborted || inputs.now() >= inputs.deadlineAtMs) {
        brokeEarly = true;
        break;
      }
      const next = await raceAbort(iterator.next(), linkedSignal);
      if (next === ABORTED) {
        brokeEarly = true;
        break;
      }
      if (next.done) break;
      const event = next.value;
      if (hasTerminal && event.kind !== 'usage') {
        grammarError = errorOf(
          'PROVIDER_PROTOCOL_ERROR',
          'provider emitted content after a terminal event',
          true,
        );
        break;
      }
      events.push(event);
      if (isCommitEvent(event)) committed = true;
      if (event.kind === 'usage') usage = event.usage;
      if (event.kind === 'finish') {
        if (event.usage) usage = event.usage;
        finished = true;
        hasTerminal = true;
        continue;
      }
      if (event.kind === 'error') {
        if (hasTerminal) {
          grammarError = errorOf(
            'PROVIDER_PROTOCOL_ERROR',
            'provider emitted a second terminal event',
            true,
          );
          break;
        }
        terminalError = event.error;
        hasTerminal = true;
        break;
      }
    }
  } catch {
    // Iterator failure mid-stream: commitment and prefix decide the outcome.
    if (committed) {
      const settled = settleWithUsage(ledger, held, usage, inputs.priceUsage);
      return {
        kind: 'interrupted',
        candidateId: entry.candidateId,
        actualModel: response.actual,
        events,
        interruptReason: 'provider_error',
        usage,
        ledger: settled,
      };
    }
    const settled = reconcileReservation(ledger, held, { certain: false });
    return {
      kind: 'failed',
      candidateId: entry.candidateId,
      events,
      error: errorOf('STREAM_INTERRUPTED', 'provider stream threw mid-iteration', true),
      ledger: settled.ok ? settled.value : ledger,
    };
  }

  if (grammarError) {
    if (committed) {
      const settled = settleWithUsage(ledger, held, usage, inputs.priceUsage);
      return {
        kind: 'interrupted',
        candidateId: entry.candidateId,
        actualModel: response.actual,
        events,
        interruptReason: 'provider_error',
        usage,
        ledger: settled,
      };
    }
    const settled = reconcileReservation(ledger, held, { certain: false });
    return {
      kind: 'failed',
      candidateId: entry.candidateId,
      events,
      error: grammarError,
      ledger: settled.ok ? settled.value : ledger,
    };
  }

  // A naturally drained stream is classified by what it carried, even if an
  // abort or deadline landed afterwards: completed work stays completed.
  // An abort that truncates the stream explains a missing terminal event.
  if (!brokeEarly) {
    if (terminalError) {
      // A provider error after visible output interrupts with the delivered
      // prefix: never retry or fall back past a commitment.
      if (committed) {
        const settled = settleWithUsage(ledger, held, usage, inputs.priceUsage);
        return {
          kind: 'interrupted',
          candidateId: entry.candidateId,
          actualModel: response.actual,
          events,
          interruptReason: 'provider_error',
          usage,
          ledger: settled,
        };
      }
      const settled = reconcileReservation(ledger, held, { certain: false });
      return {
        kind: 'failed',
        candidateId: entry.candidateId,
        events,
        error: terminalError,
        ledger: settled.ok ? settled.value : ledger,
      };
    }
    if (!finished && events.find(isTerminalEvent) === undefined) {
      if (signal.aborted) {
        const settled = reconcileReservation(ledger, held, { certain: false });
        return {
          kind: 'interrupted',
          candidateId: entry.candidateId,
          actualModel: response.actual,
          events,
          interruptReason: 'cancelled',
          usage,
          ledger: settled.ok ? settled.value : ledger,
        };
      }
      if (committed) {
        const settled = settleWithUsage(ledger, held, usage, inputs.priceUsage);
        return {
          kind: 'interrupted',
          candidateId: entry.candidateId,
          actualModel: response.actual,
          events,
          interruptReason: 'provider_error',
          usage,
          ledger: settled,
        };
      }
      const settled = reconcileReservation(ledger, held, { certain: false });
      return {
        kind: 'failed',
        candidateId: entry.candidateId,
        events,
        error: errorOf(
          'STREAM_INTERRUPTED',
          'provider stream ended without a terminal event',
          true,
        ),
        ledger: settled.ok ? settled.value : ledger,
      };
    }
    const settled = settleWithUsage(ledger, held, usage, inputs.priceUsage);
    return {
      kind: 'completed',
      candidateId: entry.candidateId,
      actualModel: response.actual,
      events,
      usage,
      ledger: settled,
    };
  }

  if (signal.aborted && !committed) {
    const settled = reconcileReservation(ledger, held, { certain: false });
    return {
      kind: 'interrupted',
      candidateId: entry.candidateId,
      actualModel: response.actual,
      events,
      interruptReason: 'cancelled',
      usage,
      ledger: settled.ok ? settled.value : ledger,
    };
  }
  if (committed) {
    const settled = settleWithUsage(ledger, held, usage, inputs.priceUsage);
    return {
      kind: 'interrupted',
      candidateId: entry.candidateId,
      actualModel: response.actual,
      events,
      interruptReason: signal.aborted ? 'cancelled' : 'deadline_exceeded',
      usage,
      ledger: settled,
    };
  }
  if (inputs.now() >= inputs.deadlineAtMs) {
    const settled = reconcileReservation(ledger, held, { certain: false });
    return {
      kind: 'interrupted',
      candidateId: entry.candidateId,
      actualModel: response.actual,
      events,
      interruptReason: 'deadline_exceeded',
      usage,
      ledger: settled.ok ? settled.value : ledger,
    };
  }
  // Stall backstop fired with time remaining: retryable transport failure.
  const settled = reconcileReservation(ledger, held, { certain: false });
  return {
    kind: 'failed',
    candidateId: entry.candidateId,
    events,
    error: errorOf('STREAM_INTERRUPTED', 'provider stalled with time remaining', true),
    ledger: settled.ok ? settled.value : ledger,
  };
}

/** Sentinel for an iteration wait resolved by abort instead of a value. */
const ABORTED = Symbol('aborted');

/** Resolve the next iterator result, ABORTED on signal fire, or propagate iterator failures. */
function raceAbort<T>(
  pending: Promise<IteratorResult<T>>,
  signal: AbortSignal,
): Promise<IteratorResult<T> | typeof ABORTED> {
  if (signal.aborted) return Promise.resolve(ABORTED);
  return new Promise<IteratorResult<T> | typeof ABORTED>((resolve, reject) => {
    const onAbort = (): void => {
      signal.removeEventListener('abort', onAbort);
      resolve(ABORTED);
    };
    signal.addEventListener('abort', onAbort, { once: true });
    pending.then(
      (value) => {
        signal.removeEventListener('abort', onAbort);
        resolve(value);
      },
      (error: unknown) => {
        signal.removeEventListener('abort', onAbort);
        if (signal.aborted) resolve(ABORTED);
        else reject(error instanceof Error ? error : new Error('iterator failed'));
      },
    );
  });
}

/** Settle a held bound: priced usage confirms exactly, otherwise the bound stays uncertain. */
function settleWithUsage(
  ledger: BudgetLedger,
  held: Money,
  usage: UsageRecord | undefined,
  priceUsage: ((usage: UsageRecord) => Money | undefined) | undefined,
): BudgetLedger {
  const priced = usage && priceUsage ? priceUsage(usage) : undefined;
  if (priced && priced.currency === held.currency) {
    const settled = reconcileReservation(ledger, held, { certain: true, confirmed: priced });
    if (settled.ok) return settled.value;
  }
  const uncertain = reconcileReservation(ledger, held, { certain: false });
  return uncertain.ok ? uncertain.value : ledger;
}

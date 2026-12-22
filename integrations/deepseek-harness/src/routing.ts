// Production prepare-before-log routing for the DSH connector (T037).
// Reads pending input before history commitment (system-prompt/assemble),
// prepares one Heimdall route through @heimdall/sdk, and replaces the
// provider/model at agent/request before prepareCall — the pattern proven by
// the T007 spike (see spike/heimdall-prepare.ts and
// docs/research/dsh-spike-findings-2026-09-22.md), here backed by the real
// gateway instead of the fake.
//
// Two rules keep selection cheap and explicit:
// 1. Digest reuse: identical pending input + visible tools reuse the stored
//    decision. Heimdall does not select on every iteration.
// 2. Explicit pin: when the agent carries a non-Heimdall provider/model pin,
//    the connector passes through without calling Heimdall at all.

import { digestCanonical } from '@heimdall/contracts';
import type {
  HeimdallClient,
  SdkStream,
} from '@heimdall/sdk';
import type {
  Message,
  RouteRequest,
  RoutingState,
  ToolDefinition,
} from '@heimdall/contracts';
import { dshLlmError } from './dsh-types.js';
import { assembleSelectedTools } from './tools.js';
import { handleRequestError, type RecoveryTracker } from './recovery.js';
import type {
  DshAgentOptions,
  DshHostContext,
  DshLlmCallConfig,
  DshMessage,
  DshTextBlock,
  DshToolResultBlock,
  DshToolSchema,
} from './dsh-types.js';
import type { PreparedDecision } from './heimdall-adapter.js';

/** Pending agent input as seen before history commitment. */
export interface PendingInput {
  readonly messages: DshMessage[];
  readonly tools: DshToolSchema[];
  readonly toolMode: 'native' | 'ptc' | 'both';
  /** Explicit DSH model pin. When set to a non-Heimdall route, Heimdall is skipped. */
  readonly explicitPin?: { readonly provider: string; readonly model: string };
}

/** Minimal agent handle for routing. Source: dsh-agent/src/types.ts:12. */
export interface RoutingAgent {
  readonly id: string;
  readonly options: DshAgentOptions;
}

/** Caller-carried routing state with revision guard. */
export interface StoredRoutingState {
  readonly state: RoutingState;
  readonly parentRevision: string;
  readonly digest: PreparedDigest;
}

/** Split digest: messages drive selection, tools drive reselection only. */
export interface PreparedDigest {
  readonly messages: string;
  readonly tools: string;
}

/**
 * Local routing-state store with revision checks. Keyed by agent/session.
 *
 * The guard is optimistic concurrency on load-then-save: callers pass the
 * parent revision they loaded (the revision their request was based on), and
 * the save is rejected only when another writer landed first. The gateway
 * issues a fresh parentRevision per route, so comparing the NEW state's
 * identity against the stored one would reject every legitimate second
 * prepare — the expectation must ride along, not be re-derived.
 */
export class RoutingStateStore {
  private readonly states = new Map<string, StoredRoutingState>();

  load(sessionKey: string): StoredRoutingState | undefined {
    return this.states.get(sessionKey);
  }

  /**
   * Save state only when no concurrent writer landed since the caller loaded
   * `expectedParent` (or when there is nothing stored yet). A mismatch means
   * a newer prepare already won: reject instead of overwriting.
   */
  save(sessionKey: string, state: RoutingState, digest: PreparedDigest, expectedParent?: string): void {
    const current = this.states.get(sessionKey);
    if (current !== undefined && expectedParent !== undefined && current.parentRevision !== expectedParent) {
      throw dshLlmError(
        `stale routing state for ${sessionKey}: expected parent ${expectedParent}, stored ${current.parentRevision}`,
        'STALE_ROUTING_STATE',
      );
    }
    this.states.set(sessionKey, { state, parentRevision: state.parentRevision ?? '', digest });
  }

  clear(sessionKey: string): void {
    this.states.delete(sessionKey);
  }
}

export interface HeimdallRoutingDeps {
  readonly client: HeimdallClient;
  readonly applicationProfile: 'coding-agent' | 'chat' | 'rag';
  readonly policyRef: string;
  readonly providerRoute: string;
  readonly getPending: (agent: RoutingAgent) => PendingInput;
  readonly getSessionKey: (agent: RoutingAgent) => string;
  readonly store: RoutingStateStore;
  /** Prepared decisions visible to the adapter, keyed by session key. */
  readonly decisions: Map<string, PreparedDecision>;
  /**
   * Tool filtering mode. 'heimdall' narrows the assembly to the selected
   * set; 'passthrough' leaves DSH visibility untouched (Heimdall still
   * selects, but nothing is applied). Defaults to 'heimdall'.
   */
  readonly toolFiltering?: 'heimdall' | 'passthrough';
  /**
   * Recovery tracker for caller-coordinated fallback. When present, the
   * request-error seam advances through prepared fallbacks; when absent,
   * errors only delegate (T037 behavior).
   */
  readonly recovery?: RecoveryTracker;
}

function digestOf(messages: DshMessage[], tools: DshToolSchema[]): PreparedDigest {
  return {
    messages: digestCanonical({
      scope: 'heimdall-connector-messages-v1',
      messages: messages.map((message) => ({
        role: message.role,
        content: message.content.map((block) =>
          block.type === 'text'
            ? { type: 'text', text: block.text }
            : block.type === 'tool-result'
              ? { type: 'tool-result', toolCallId: block.toolCallId }
              : { type: block.type },
        ),
      })),
    }),
    tools: digestCanonical({
      scope: 'heimdall-connector-tools-v1',
      tools: tools.map((tool) => [tool.name, tool.description]),
    }),
  };
}

/** Map DSH user content to native messages. Text and tool results only; the rest fail clearly. */
export function toNativeMessages(messages: DshMessage[]): Message[] {
  const out: Message[] = [];
  for (const message of messages) {
    const blocks: { type: 'text'; text: string }[] = [];
    for (const block of message.content) {
      if (block.type === 'text') {
        blocks.push({ type: 'text', text: (block as DshTextBlock).text });
      } else if (block.type === 'tool-result') {
        const result = block as DshToolResultBlock;
        const text = result.content
          .filter((part) => part.type === 'text')
          .map((part) => (part as { text: string }).text)
          .join('\n');
        out.push({ role: 'tool', content: [{ type: 'text', text }], toolCallId: result.toolCallId } as Message);
      } else {
        throw dshLlmError(
          `unsupported content block type for Heimdall routing: ${block.type}`,
          'UNSUPPORTED_OPTION',
        );
      }
    }
    if (blocks.length > 0) out.push({ role: message.role, content: blocks } as Message);
  }
  if (out.length === 0) throw dshLlmError('no routable message content', 'INVALID_ARGS');
  return out;
}

/** Map visible tool schemas to the native catalog. Shared by per-agent and global installs. */
export function toNativeTools(tools: DshToolSchema[]): ToolDefinition[] {
  return tools.map((tool) => ({
    id: tool.name,
    description: tool.description.length > 0 ? tool.description : `Function tool ${tool.name}`,
    inputSchema: tool.parameters,
    sideEffect: 'read' as const,
    version: 'v1',
    essential: false,
  }));
}

export type PrepareOutcome =
  | { readonly kind: 'prepared'; readonly decision: PreparedDecision; readonly reused: boolean }
  | { readonly kind: 'pinned-passthrough' };

/**
 * Prepare a Heimdall route when needed. Skips the gateway entirely for
 * explicit non-Heimdall pins and for input identical to the stored decision.
 */
export async function prepareIfNeeded(
  agent: RoutingAgent,
  deps: HeimdallRoutingDeps,
): Promise<PrepareOutcome> {
  return prepareWithPending({
    pending: deps.getPending(agent),
    agentProvider: agent.options.provider,
    sessionKey: deps.getSessionKey(agent),
    deps,
  });
}

/** Route dependencies shared by the per-agent and global installs. */
export type PrepareDeps = Pick<
  HeimdallRoutingDeps,
  'client' | 'applicationProfile' | 'policyRef' | 'providerRoute' | 'store' | 'decisions'
>;

/**
 * Prepare core over explicit pending input. The per-agent install resolves
 * pending through its host callback; the global install resolves it per event
 * (pre-step batch plus the assembly's visible tools). Behavior is identical
 * once pending is fixed.
 */
export async function prepareWithPending(args: {
  readonly pending: PendingInput;
  /** Agent-options provider override, when the host exposes one. */
  readonly agentProvider: string | undefined;
  readonly sessionKey: string;
  readonly deps: PrepareDeps;
}): Promise<PrepareOutcome> {
  const { pending, sessionKey, deps } = args;
  // An explicit non-Heimdall pin names its own route: pass through untouched,
  // without calling Heimdall at all.
  if (pending.explicitPin !== undefined && pending.explicitPin.provider !== deps.providerRoute) {
    return { kind: 'pinned-passthrough' };
  }
  if (args.agentProvider !== undefined && args.agentProvider !== deps.providerRoute) {
    return { kind: 'pinned-passthrough' };
  }

  const digest = digestOf(pending.messages, pending.tools);
  const stored = deps.store.load(sessionKey);
  const current = deps.decisions.get(sessionKey);
  if (
    stored !== undefined &&
    current !== undefined &&
    stored.digest.messages === digest.messages &&
    stored.digest.tools === digest.tools
  ) {
    // Same input, same tools: retain without selecting again.
    return { kind: 'prepared', decision: current, reused: true };
  }

  // Tool-only change on identical messages: reselect tools without switching
  // models. The permissive pin keeps the stored candidate when still
  // eligible; the gateway falls through to normal ranking otherwise.
  const toolOnlyChange =
    stored !== undefined && current !== undefined && stored.digest.messages === digest.messages;
  const pin =
    toolOnlyChange && current !== undefined
      ? { candidate: current.candidateId as never, allowFallback: true }
      : undefined;

  const request: RouteRequest = {
    applicationProfile: deps.applicationProfile,
    policyRef: deps.policyRef as RouteRequest['policyRef'],
    messages: toNativeMessages(pending.messages) as RouteRequest['messages'],
    toolSelection: { enabled: true, catalog: toNativeTools(pending.tools) },
    ...(stored === undefined ? {} : { routingState: stored.state }),
    ...(pin === undefined ? {} : { modelPin: pin }),
  };
  const response = await deps.client.route(request);
  if (!response.ok) {
    throw dshLlmError(
      `Heimdall route failed: ${response.error.message}`,
      `HEIMDALL_${response.error.code}`,
    );
  }
  const route = response.value;
  const decision: PreparedDecision = {
    candidateId: route.candidateId,
    decisionId: route.decisionId,
    routingState: route.routingState,
    selectedToolIds: [...route.selectedToolIds],
    fallbacks: [...route.rankedFallbacks],
  };
  // Guard the load-then-save race: the route was computed from the stored
  // state loaded above, so its parent is the only acceptable predecessor.
  deps.store.save(sessionKey, route.routingState, digest, stored?.parentRevision);
  deps.decisions.set(sessionKey, decision);
  return { kind: 'prepared', decision, reused: false };
}

/**
 * Shared fallback-advance writer: moves the decision AND the stored routing
 * state to the fallback candidate, so the fallback invoke and the next turn's
 * prepare both name it as prior. Retention would otherwise flap back to the
 * failed primary and contradict the durable log.
 */
export function advanceDecisionTo(
  decisions: Map<string, PreparedDecision>,
  store: RoutingStateStore,
  sessionKey: string,
  candidateId: string,
): void {
  const current = decisions.get(sessionKey);
  if (!current) return;
  const routingState = { ...current.routingState, priorCandidate: candidateId };
  decisions.set(sessionKey, { ...current, candidateId, routingState });
  const stored = store.load(sessionKey);
  if (stored !== undefined) {
    // Same revision, new prior: the digest is untouched (input unchanged), so
    // the loaded parent still matches and the guard below cannot trip.
    store.save(sessionKey, routingState, stored.digest, stored.parentRevision);
  }
}

/**
 * Install prepare-before-log routing on an agent's scoped context. Must be
 * registered before any existing model-selection plugin: outermost waterfall
 * wins (proven by the T007 spike composition test). The same ordering gives
 * the request-error seam first shot at fallback: when it advances it returns
 * without delegating (inner llm-retry/compaction owners never see the
 * failure); when it delegates, their budgets are untouched.
 *
 * Session-key contract: getSessionKey SHOULD return the DSH session id that
 * arrives as GenerateOptions.sessionId, so the adapter's commit signals land
 * in the same recovery bucket the request-error handler reads. A mismatch
 * would misclassify post-commit failures as pre-commit.
 */
export function installHeimdallRouting(
  agentCtx: DshHostContext,
  agent: RoutingAgent,
  deps: HeimdallRoutingDeps,
): () => void {
  let prepared: PreparedDecision | undefined;

  const disposeAssemble = agentCtx.on(
    'system-prompt/assemble',
    async (assembly: {
      variables: Record<string, string | undefined>;
      sections: unknown[];
      contexts: unknown[];
      tools: unknown[];
    }, _context: unknown, next: () => Promise<typeof assembly>) => {
      const base = await next();
      const outcome = await prepareIfNeeded(agent, deps);
      if (outcome.kind === 'pinned-passthrough') return base;
      prepared = outcome.decision;
      // Apply the selected definitions before the log freeze: the loop
      // builds the durable header from this waterfall's returned tools, so
      // the header reconstructs exactly the model-visible set. Same object
      // refs keep descriptions consistent with visibility.
      let tools = base.tools as DshToolSchema[];
      if ((deps.toolFiltering ?? 'heimdall') === 'heimdall') {
        const mode = deps.getPending(agent).toolMode;
        tools = [...assembleSelectedTools(outcome.decision.selectedToolIds, tools, mode).selected];
      }
      return {
        ...base,
        tools,
        variables: {
          ...base.variables,
          provider: deps.providerRoute,
          model: outcome.decision.candidateId,
        },
      };
    },
  );

  const disposeRequest = agentCtx.on(
    'agent/request',
    async (_payload: unknown, next: () => Promise<DshLlmCallConfig>) => {
      const resolved = await next();
      // A committed turn that succeeds never reaches request-error, so clear
      // any leftover commit flag before the new stream sets it again. Without
      // this, a later turn's pre-content failure would look post-commit.
      deps.recovery?.clearCommitted(deps.getSessionKey(agent));
      // Refresh from the map every time: recovery may have advanced the
      // decision after this closure captured it. The request always names
      // the current prepared candidate, never a stale one.
      const fresh = deps.decisions.get(deps.getSessionKey(agent));
      if (fresh !== undefined) prepared = fresh;
      if (!prepared) return resolved;
      return { ...resolved, provider: deps.providerRoute, model: prepared.candidateId };
    },
  );

  const disposeError = agentCtx.on(
    'agent/request-error',
    async (
      payload: { failure: { code: string; message?: string }; turn: number; step: number; provider: string; signal: AbortSignal },
      next: () => Promise<{ kind: 'retry' } | undefined>,
    ) => {
      if (!deps.recovery) {
        // Observe only: caller-coordinated fallback belongs to T039. Delegating
        // keeps llm-retry and compaction owners in charge of recovery.
        return next();
      }
      return handleRequestError(
        agent.id,
        {
          turn: payload.turn,
          step: payload.step,
          provider: payload.provider,
          failure: { code: payload.failure.code, message: payload.failure.message ?? '' },
          signal: payload.signal,
        },
        next,
        {
          getSessionKey: (agentId) => (agentId === agent.id ? deps.getSessionKey(agent) : agentId),
          currentDecision: (sessionKey) => deps.decisions.get(sessionKey),
          advanceDecision: (sessionKey, candidateId) =>
            advanceDecisionTo(deps.decisions, deps.store, sessionKey, candidateId),
          tracker: deps.recovery,
        },
      );
    },
  );

  return () => {
    disposeAssemble();
    disposeRequest();
    disposeError();
  };
}

/**
 * Live agent handle resolved per event. Structural mirror of the runtime face
 * (agent-loop/src/agent.ts:98-100): the public id plus the options and
 * session the loop itself reads. Everything is optional except the id, so
 * hosts that expose less still route (pins degrade to the request-time
 * fail-safe below).
 */
export interface LiveAgent {
  readonly id: string;
  readonly options?: {
    readonly provider?: string;
    readonly model?: string;
    readonly maxTokens?: number;
  };
  readonly session?: { readonly id?: string };
}

/** Live pending batch stashed from the approved pre-step decision. */
export type LivePendingMessage = Pick<DshMessage, 'role' | 'content'> & { readonly role: 'user' };

export interface GlobalRoutingDeps {
  readonly client: HeimdallClient;
  readonly applicationProfile: 'coding-agent' | 'chat' | 'rag';
  readonly policyRef: string;
  readonly providerRoute: string;
  readonly store: RoutingStateStore;
  /** Prepared decisions visible to the adapter, keyed by session key. */
  readonly decisions: Map<string, PreparedDecision>;
  readonly toolFiltering?: 'heimdall' | 'passthrough';
  readonly recovery?: RecoveryTracker;
  /** Operator-declared tool presentation for the fleet (V1 text slice: 'native'). */
  readonly toolMode: 'native' | 'ptc' | 'both';
}

/** Default session key: the live session id, falling back to the agent id. */
export function defaultSessionKey(agent: LiveAgent): string {
  return agent.session?.id ?? agent.id;
}

/**
 * Install prepare-before-log routing globally for loader boots. Same three
 * seams as the per-agent install, plus an observe-only `agent/inbox/claimed`
 * accumulation: the loop claims the step's inbox batch (agent.ts) immediately
 * before assembling the prompt, so each claim is followed by exactly its own
 * assembly before any other claim can land (the driver is serial per agent).
 * The assembly consumes and clears the accumulated batch.
 *
 * Differences from the per-agent install, all load-bearing for shared boots:
 * assembly without an agent (diagnostics) or without a captured batch
 * (auxiliary flows) passes through untouched instead of failing — failing
 * there would break flows Heimdall does not own. The request seam additionally
 * refuses to hijack a non-Heimdall resolved provider, so an operator pin (or
 * unreadable options) always wins over a stale prepared decision.
 */
export function installHeimdallGlobal(
  hostCtx: DshHostContext,
  deps: GlobalRoutingDeps,
  hooks: {
    readonly sessionKeyOf?: (agent: LiveAgent) => string;
    readonly agentProviderOf?: (agent: LiveAgent) => string | undefined;
  } = {},
): () => void {
  const sessionKeyOf = hooks.sessionKeyOf ?? defaultSessionKey;
  const agentProviderOf = hooks.agentProviderOf ?? ((agent) => agent.options?.provider);
  const pendingBySession = new Map<string, DshMessage[]>();

  const disposeClaimed = hostCtx.on(
    'agent/inbox/claimed',
    (payload: { agent: LiveAgent; message: LivePendingMessage }) => {
      // Observe only: accumulate the claimed batch. The claim runs
      // immediately before its assembly with no interleaving claim, so the
      // assembly below always finds exactly its own step's batch.
      const key = sessionKeyOf(payload.agent);
      const batch = pendingBySession.get(key) ?? [];
      batch.push({ role: 'user', content: [...payload.message.content] });
      pendingBySession.set(key, batch);
    },
  );

  const disposeAssemble = hostCtx.on(
    'system-prompt/assemble',
    async (
      assembly: {
        variables: Record<string, string | undefined>;
        sections: unknown[];
        contexts: unknown[];
        tools: unknown[];
      },
      context: { agent?: LiveAgent } | undefined,
      next: () => Promise<typeof assembly>,
    ) => {
      const base = await next();
      const agent = context?.agent;
      if (!agent) return base;
      const sessionKey = sessionKeyOf(agent);
      const stashed = pendingBySession.get(sessionKey);
      pendingBySession.delete(sessionKey);
      if (!stashed) return base;
      const pending: PendingInput = {
        messages: stashed,
        tools: base.tools as DshToolSchema[],
        toolMode: deps.toolMode,
        ...(agentProviderOf(agent) === undefined
          ? {}
          : {
              explicitPin: {
                provider: agentProviderOf(agent) as string,
                model: agent.options?.model ?? '',
              },
            }),
      };
      const outcome = await prepareWithPending({
        pending,
        agentProvider: agentProviderOf(agent),
        sessionKey,
        deps,
      });
      if (outcome.kind === 'pinned-passthrough') return base;
      let tools = base.tools as DshToolSchema[];
      if ((deps.toolFiltering ?? 'heimdall') === 'heimdall') {
        tools = [...assembleSelectedTools(outcome.decision.selectedToolIds, tools, deps.toolMode).selected];
      }
      return {
        ...base,
        tools,
        variables: {
          ...base.variables,
          provider: deps.providerRoute,
          model: outcome.decision.candidateId,
        },
      };
    },
  );

  const disposeRequest = hostCtx.on(
    'agent/request',
    async (payload: { agent: LiveAgent }, next: () => Promise<DshLlmCallConfig>) => {
      const resolved = await next();
      const sessionKey = sessionKeyOf(payload.agent);
      deps.recovery?.clearCommitted(sessionKey);
      const prepared = deps.decisions.get(sessionKey);
      if (!prepared) return resolved;
      // Fail-safe: never hijack another route. An operator pin (or options
      // the host did not expose at assemble time) always wins over a
      // prepared decision made for the Heimdall route.
      if (resolved.provider !== deps.providerRoute) return resolved;
      return { ...resolved, provider: deps.providerRoute, model: prepared.candidateId };
    },
  );

  const disposeError = hostCtx.on(
    'agent/request-error',
    async (
      payload: {
        agent: LiveAgent;
        failure: { code: string; message?: string };
        turn: number;
        step: number;
        provider: string;
        signal: AbortSignal;
      },
      next: () => Promise<{ kind: 'retry' } | undefined>,
    ) => {
      if (!deps.recovery) return next();
      const agent = payload.agent;
      return handleRequestError(
        agent.id,
        {
          turn: payload.turn,
          step: payload.step,
          provider: payload.provider,
          failure: { code: payload.failure.code, message: payload.failure.message ?? '' },
          signal: payload.signal,
        },
        next,
        {
          getSessionKey: (agentId) => (agentId === agent.id ? sessionKeyOf(agent) : agentId),
          currentDecision: (sessionKey) => deps.decisions.get(sessionKey),
          advanceDecision: (sessionKey, candidateId) =>
            advanceDecisionTo(deps.decisions, deps.store, sessionKey, candidateId),
          tracker: deps.recovery,
        },
      );
    },
  );

  return () => {
    disposeClaimed();
    disposeAssemble();
    disposeRequest();
    disposeError();
  };
}

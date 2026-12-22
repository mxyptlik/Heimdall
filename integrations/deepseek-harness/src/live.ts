// Loader-shaped live install for real DSH boots (T040a). Registers the
// Heimdall provider route and installs prepare/request/request-error routing
// globally (outermost), deriving pending input per event instead of from a
// closure agent:
//
// - Pending messages come from the approved `agent/pre-step` batch, stashed
//   per session and consumed at the following assembly. Mapping to the native
//   request is text plus prior tool results only; anything else fails loudly
//   with UNSUPPORTED_OPTION at assemble time (never silently dropped).
// - The tool catalog comes from the assembly event's own visible set.
// - The session key defaults to the live session id (agent id fallback).
// - Explicit pins ride the live agent options; when options are missing or a
//   resolved provider names another route, the request seam passes through
//   instead of hijacking.
//
// Structural DSH types only (dsh-types.ts); no upstream imports, mirroring
// the T037 connector rule. Load in a profile patch with an absolute `name:`
// path; cross-tree `@heimdall/*` imports resolve through the workspace
// node_modules under the DSH tsx hook (proven by the T040a boot probe).

import { HeimdallClient } from '@heimdall/sdk';
import { HeimdallAdapter, type PreparedDecision } from './heimdall-adapter.js';
import { RoutingStateStore, installHeimdallGlobal } from './routing.js';
import { RecoveryTracker } from './recovery.js';
import { createCapabilitiesFetcher, validateConnectorConfig } from './plugin.js';
import type { DshHostContext, DshLlmAdapter } from './dsh-types.js';

export const name = 'heimdall-live';
export const inject = ['llm'];

export interface HeimdallLiveConfig {
  /** Gateway base URL, e.g. https://heimdall.example.com. Never commit secrets alongside it. */
  readonly baseUrl: string;
  /** Gateway API key. Inject from the environment (!!js process.env.HEIMDALL_API_KEY). */
  readonly apiKey: string;
  /** Policy version for routing metadata. */
  readonly policyRef: string;
  /** Application profile for routed requests. Defaults to 'coding-agent'. */
  readonly applicationProfile?: 'coding-agent' | 'chat' | 'rag';
  /** Provider route to register. Defaults to 'heimdall'. */
  readonly providerRoute?: string;
  /** Operator-declared tool presentation for the fleet. Defaults to 'native'. */
  readonly toolMode?: 'native' | 'ptc' | 'both';
  /** Fetch implementation for testing. */
  readonly fetch?: typeof globalThis.fetch;
}

/**
 * Cordis apply: validate config, register the Heimdall provider route, and
 * install global prepare/request/request-error routing. Returns the routing
 * disposer (adapter registration is owned by the loader lifecycle).
 */
export function apply(ctx: DshHostContext, config: HeimdallLiveConfig): () => void {
  validateConnectorConfig(config);
  if (
    config.toolMode !== undefined &&
    config.toolMode !== 'native' &&
    config.toolMode !== 'ptc' &&
    config.toolMode !== 'both'
  ) {
    throw new Error('heimdall-live Config.toolMode must be native, ptc, or both');
  }
  const providerRoute = config.providerRoute ?? 'heimdall';
  const client = new HeimdallClient({
    baseUrl: config.baseUrl,
    apiKey: config.apiKey,
    ...(config.fetch === undefined ? {} : { fetch: config.fetch }),
  });
  const store = new RoutingStateStore();
  const decisions = new Map<string, PreparedDecision>();
  const tracker = new RecoveryTracker();
  const { capabilitiesFor } = createCapabilitiesFetcher(client);
  const adapter = new HeimdallAdapter({
    client,
    applicationProfile: config.applicationProfile ?? 'coding-agent',
    policyRef: config.policyRef,
    capabilitiesFor,
    currentDecision: (sessionId) => (sessionId === undefined ? undefined : decisions.get(sessionId)),
    onFirstContent: (sessionId) => {
      if (sessionId !== undefined) tracker.noteCommitted(sessionId);
    },
  });
  ctx.llm.registerAdapter([providerRoute], adapter as DshLlmAdapter);
  return installHeimdallGlobal(ctx, {
    client,
    applicationProfile: config.applicationProfile ?? 'coding-agent',
    policyRef: config.policyRef,
    providerRoute,
    store,
    decisions,
    recovery: tracker,
    toolMode: config.toolMode ?? 'native',
  });
}

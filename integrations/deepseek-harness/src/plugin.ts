// Heimdall Cordis plugin for DeepSeek Harness (T037). External function
// plugin per packages/AGENTS.md: named exports, no default export, no private
// agent-loop imports. Registers the `heimdall` provider route backed by the
// real gateway through @heimdall/sdk.
//
// Deviation (documented, no silent gap): DSH plugins usually declare `Config`
// as a schemastery schema, but schemastery is not a connector dependency, so
// apply() validates the plain config object instead and throws on missing or
// malformed required fields. Wire the per-agent prepare step with
// installForAgent from the agent factory; see profiles/heimdall-v1.yml.

import { HeimdallClient } from '@heimdall/sdk';
import type { CandidateProfile } from '@heimdall/contracts';
import { HeimdallAdapter, type CandidateCapabilities } from './heimdall-adapter.js';
import {
  RoutingStateStore,
  installHeimdallRouting,
  type HeimdallRoutingDeps,
  type PendingInput,
  type RoutingAgent,
} from './routing.js';
import { RecoveryTracker } from './recovery.js';
import type { DshHostContext, DshLlmAdapter } from './dsh-types.js';
import type { PreparedDecision } from './heimdall-adapter.js';

export const name = 'heimdall-connector';
export const inject = ['llm'];

export interface HeimdallPluginConfig {
  /** Gateway base URL, e.g. https://heimdall.example.com. Never commit secrets alongside it. */
  readonly baseUrl: string;
  /** Gateway API key. Inject from the environment (!!js process.env.HEIMDALL_API_KEY). */
  readonly apiKey: string;
  /** Policy version for compat-style routing metadata. */
  readonly policyRef: string;
  /** Application profile for routed requests. Defaults to 'coding-agent'. */
  readonly applicationProfile?: 'coding-agent' | 'chat' | 'rag';
  /** Provider route to register. Defaults to 'heimdall'. */
  readonly providerRoute?: string;
  /** Fetch implementation for testing. */
  readonly fetch?: typeof globalThis.fetch;
}

export interface ConnectorHandle {
  readonly client: HeimdallClient;
  readonly adapter: HeimdallAdapter;
  readonly store: RoutingStateStore;
  readonly decisions: Map<string, PreparedDecision>;
  readonly tracker: RecoveryTracker;
  readonly providerRoute: string;
  readonly dispose: () => void;
}

export function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null;
}

/** Fail loudly on malformed connector config instead of guessing. Shared by the factory and live installs. */
export function validateConnectorConfig(config: {
  readonly baseUrl: unknown;
  readonly apiKey: unknown;
  readonly policyRef: unknown;
}): void {
  if (!isRecord(config)) throw new Error('heimdall-connector Config must be an object');
  if (typeof config['baseUrl'] !== 'string' || !/^https?:\/\//.test(config['baseUrl'] as string)) {
    throw new Error('heimdall-connector Config.baseUrl must be an http(s) URL');
  }
  if (typeof config['apiKey'] !== 'string' || (config['apiKey'] as string).length === 0) {
    throw new Error('heimdall-connector Config.apiKey must be a non-empty string');
  }
  if (typeof config['policyRef'] !== 'string' || (config['policyRef'] as string).length === 0) {
    throw new Error('heimdall-connector Config.policyRef must be a non-empty string');
  }
}

function validateConfig(config: HeimdallPluginConfig): void {
  validateConnectorConfig(config);
}

function capabilitiesFromProfile(profile: CandidateProfile): CandidateCapabilities {
  const modalities: string[] = [];
  for (const [modality, state] of Object.entries(profile.modalities)) {
    if (state === 'verified') modalities.push(modality);
  }
  return {
    candidateId: profile.candidateId,
    providerFamily: profile.providerFamily,
    revision: profile.revision,
    contextWindow: profile.capacity.safeInputTokens + profile.capacity.safeOutputTokens,
    inputModalities: modalities,
  };
}

/**
 * Catalog-backed capability lookup with a 60s process-local cache. Shared by
 * the factory and live installs so both report actual candidate capabilities.
 */
export function createCapabilitiesFetcher(client: HeimdallClient): {
  capabilitiesFor: (candidateId: string) => Promise<CandidateCapabilities | undefined>;
} {
  let catalogCache: { at: number; byId: Map<string, CandidateCapabilities> } | undefined;
  const capabilitiesFor = async (candidateId: string): Promise<CandidateCapabilities | undefined> => {
    const now = Date.now();
    if (catalogCache === undefined || now - catalogCache.at > 60000) {
      const listed = await client.listModels();
      if (listed.ok) {
        const byId = new Map<string, CandidateCapabilities>();
        for (const profile of listed.value.records) {
          byId.set(profile.candidateId, capabilitiesFromProfile(profile));
        }
        catalogCache = { at: now, byId };
      } else if (catalogCache === undefined) {
        return undefined;
      }
    }
    return catalogCache?.byId.get(candidateId);
  };
  return { capabilitiesFor };
}

/**
 * Build a connector handle without registering. Hosts and tests use this;
 * apply() adds registration on the host context.
 */
export function createConnector(config: HeimdallPluginConfig): Omit<ConnectorHandle, 'dispose'> & {
  register: (ctx: DshHostContext) => () => void;
} {
  validateConfig(config);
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
    // First content commits feed the recovery tracker: a later failure for
    // the same session is post-commit and must never retry transparently.
    onFirstContent: (sessionId) => {
      if (sessionId !== undefined) tracker.noteCommitted(sessionId);
    },
  });

  return {
    client,
    adapter,
    store,
    decisions,
    tracker,
    providerRoute,
    register: (ctx: DshHostContext) => ctx.llm.registerAdapter([providerRoute], adapter as DshLlmAdapter),
  };
}

/**
 * Install prepare-before-log routing for one agent. Call from the agent
 * factory with the agent-scoped context (like installModelSelection), and
 * register this install before any existing model-selection plugin:
 * outermost waterfall wins.
 *
 * Session-key contract: getSessionKey SHOULD return the DSH session id that
 * arrives as GenerateOptions.sessionId, so the adapter's commit signals land
 * in the same recovery bucket the request-error handler reads.
 */
export function installForAgent(
  agentCtx: DshHostContext,
  agent: RoutingAgent,
  handle: Pick<ConnectorHandle, 'client' | 'store' | 'decisions' | 'tracker' | 'providerRoute'>,
  wiring: {
    readonly applicationProfile: 'coding-agent' | 'chat' | 'rag';
    readonly policyRef: string;
    readonly getPending: (agent: RoutingAgent) => PendingInput;
    readonly getSessionKey: (agent: RoutingAgent) => string;
    readonly toolFiltering?: 'heimdall' | 'passthrough';
  },
): () => void {
  const deps: HeimdallRoutingDeps = {
    client: handle.client,
    applicationProfile: wiring.applicationProfile,
    policyRef: wiring.policyRef,
    providerRoute: handle.providerRoute,
    getPending: wiring.getPending,
    getSessionKey: wiring.getSessionKey,
    store: handle.store,
    decisions: handle.decisions,
    recovery: handle.tracker,
    ...(wiring.toolFiltering === undefined ? {} : { toolFiltering: wiring.toolFiltering }),
  };
  // Point the shared adapter at this agent's decision. The adapter is
  // registered once per provider route; per-agent decisions ride the map.
  return installHeimdallRouting(agentCtx, agent, deps);
}

/**
 * Cordis apply: validate config, build the connector, register the provider
 * route. Returns the registration disposer.
 */
export function apply(ctx: DshHostContext, config: HeimdallPluginConfig): () => void {
  const handle = createConnector(config);
  return handle.register(ctx);
}

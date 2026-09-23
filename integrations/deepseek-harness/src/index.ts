// External DSH connector. Spike (T007) lives in src/spike/; production
// plugin lands in T037+. May import @heimdall/sdk and @heimdall/contracts
// plus supported public DSH packages. Must never import private agent-loop
// internals or server modules.
import { SDK_VERSION } from '@heimdall/sdk';

export const CONNECTOR_SDK_VERSION = SDK_VERSION;
export { installHeimdallPrepare } from './spike/heimdall-prepare.js';
export { payloadDigest, verifyBinding } from './spike/canonical-binding.js';
export { HeimdallAdapter } from './heimdall-adapter.js';
export type { CandidateCapabilities, HeimdallAdapterDeps, PreparedDecision } from './heimdall-adapter.js';
export { assembleSelectedTools, guardEmittedToolCall } from './tools.js';
export type { AssembledTools, ToolAssemblyMode } from './tools.js';
export {
  RoutingStateStore,
  prepareIfNeeded,
  prepareWithPending,
  advanceDecisionTo,
  defaultSessionKey,
  installHeimdallRouting,
  installHeimdallGlobal,
} from './routing.js';
export type {
  GlobalRoutingDeps,
  HeimdallRoutingDeps,
  LiveAgent,
  LivePendingMessage,
  PendingInput,
  PrepareDeps,
  PrepareOutcome,
  RoutingAgent,
  StoredRoutingState,
} from './routing.js';
export { name, inject, apply, createConnector, installForAgent } from './plugin.js';
export type { ConnectorHandle, HeimdallPluginConfig } from './plugin.js';
export { apply as applyLive } from './live.js';
export type { HeimdallLiveConfig } from './live.js';
export { RecoveryTracker, handleRequestError } from './recovery.js';
export type { AttemptRecord, RecoveryAction, RecoveryDeps, RequestErrorPayload } from './recovery.js';
export * from './dsh-types.js';

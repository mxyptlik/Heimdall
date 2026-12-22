// Heimdall TypeScript SDK (T035). Typed client for route/invoke/tool/outcome/catalog.
// May import @heimdall/contracts only. Must never import server internals.
import { CONTRACTS_VERSION } from '@heimdall/contracts';

export const SDK_CONTRACTS_VERSION = CONTRACTS_VERSION;
export const SDK_VERSION = '1.0.0';

export {
  HeimdallClient,
  createHeimdallClient,
  type HeimdallClientConfig,
  type RouteOptions,
  type InvokeOptions,
  type ToolSelectOptions,
  type OutcomeOptions,
  type SdkResult,
  type SdkError,
  type SdkResponse,
  type SdkStreamChunk,
  type SdkStream,
} from './client.js';

// Re-export contract types for consumers
export type {
  RouteRequest,
  RouteResult,
  ToolDefinition,
  ToolSelection,
  CandidateProfile,
  HeimdallError,
  DecisionId,
  CandidateId,
  RevisionId,
  ToolId,
  ReasonCode,
  Money,
  RoutingState,
  StreamEvent,
  ContentBlock,
  Message,
  ApplicationProfile,
  PolicyVersion,
  ActualModel,
  UsageRecord,
  DependencyVersions,
  RetentionInfo,
} from '@heimdall/contracts';

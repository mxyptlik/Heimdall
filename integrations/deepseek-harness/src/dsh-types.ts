// Structural DeepSeek Harness public API used by the production connector
// (T037). No runtime imports: the upstream checkout is excluded from
// workspaces and the boundary checker forbids connector imports of
// `deepseek-harness/*`. Every shape links to its authoritative source in the
// pinned checkout at ddefc45; tests assert by construction that the real
// waterfall/adapter signatures match (same pattern as the T007 spike).

/** Tool schema forwarded to the model. Source: dsh-llm/src/types.ts:447. */
export interface DshToolSchema {
  readonly name: string;
  readonly description: string;
  readonly parameters: Record<string, unknown>;
}

/** LlmCallConfig as stored in EpochHeader. Source: dsh-llm/src/call-config.ts:23. */
export interface DshLlmCallConfig {
  readonly provider: string;
  readonly model: string;
  readonly reasoningEffort?: string;
  readonly maxTokens?: number;
}

/** Text block. Source: dsh-llm/src/types.ts:61. */
export interface DshTextBlock {
  readonly type: 'text';
  readonly text: string;
}

/** Reasoning block. Source: dsh-llm/src/types.ts:67. */
export interface DshReasoningBlock {
  readonly type: 'reasoning';
  readonly text: string;
}

/** Model tool call. Source: dsh-llm/src/types.ts:104. */
export interface DshToolCallBlock {
  readonly type: 'tool-call';
  readonly id: string;
  readonly name: string;
  readonly arguments: string;
}

/** Tool result. Source: dsh-llm/src/types.ts:114. */
export interface DshToolResultBlock {
  readonly type: 'tool-result';
  readonly toolCallId: string;
  readonly content: DshContentBlock[];
  readonly isError?: boolean;
}

/** Content blocks relevant to the connector. Source: dsh-llm/src/types.ts:135. */
export type DshContentBlock =
  | DshTextBlock
  | DshReasoningBlock
  | DshToolCallBlock
  | DshToolResultBlock
  | { readonly type: string; [key: string]: unknown };

/** A single model request, fully assembled. Source: dsh-llm/src/types.ts:455. */
export interface DshGenerateOptions extends DshLlmCallConfig {
  readonly messages: DshMessage[];
  readonly tools?: DshToolSchema[];
  readonly system?: string;
  readonly temperature?: number;
  readonly stop?: string[];
  readonly signal?: AbortSignal;
  readonly sessionId?: string;
  /**
   * Provider-neutral classification for an auxiliary model call. Ordinary
   * conversation requests leave it unset; the loop sets it for compaction
   * summaries and session titles, which the Heimdall adapter loudly declines.
   */
  readonly purpose?: 'compaction' | 'session-title';
}

/** One durable message. Source: dsh-llm/src/message.ts:131, plus the loop's request derivation, which projects tool results into role-tool text messages (proven by e2e request logs). */
export interface DshMessage {
  readonly id?: string;
  readonly role: 'system' | 'user' | 'assistant' | 'tool';
  readonly content: DshContentBlock[];
}

/** Terminal reason. Source: dsh-llm/src/types.ts:143. */
export type DshFinishReason =
  | { readonly kind: 'stop' }
  | { readonly kind: 'tool-calls' }
  | { readonly kind: 'max-tokens' }
  | { readonly kind: 'aborted'; readonly failure: DshLlmFailure }
  | { readonly kind: 'error'; readonly failure: DshLlmFailure };

/** Token accounting. Source: dsh-llm/src/types.ts:162. */
export interface DshTokenUsage {
  readonly inputTokens: number;
  readonly outputTokens: number;
  readonly totalTokens?: number;
  readonly cacheReadTokens?: number;
  readonly cacheWriteTokens?: number;
  readonly reasoningTokens?: number;
}

/** Raw streaming protocol. Source: dsh-llm/src/types.ts:426. */
export type DshStreamChunk =
  | { readonly type: 'block-start'; readonly index: number; readonly blockType: string }
  | { readonly type: 'text-delta'; readonly index: number; readonly text: string }
  | { readonly type: 'reasoning-delta'; readonly index: number; readonly text: string }
  | {
      readonly type: 'tool-call-delta';
      readonly index: number;
      readonly id: string;
      readonly name?: string;
      readonly argumentsDelta: string;
    }
  | { readonly type: 'block-end'; readonly index: number; readonly block: DshContentBlock }
  | { readonly type: 'usage'; readonly usage: DshTokenUsage }
  | { readonly type: 'finish'; readonly reason: DshFinishReason; readonly replayState?: DshReplayEnvelope };

/** Serializable failure facts. Source: dsh-llm/src/types.ts:40. */
export interface DshLlmFailure {
  readonly message: string;
  readonly code: string;
  readonly status?: number;
  readonly providerRetryAfterMs?: number;
}

/** Structural harness error: an Error carrying a stable code. Source: dsh-llm/src/error.ts:13, src/index.ts:93. */
export interface DshLlmError extends Error {
  readonly code: string;
  readonly failure: DshLlmFailure;
}

/** Build a structural harness error. The real LlmError extends HarnessError extends Error. */
export function dshLlmError(message: string, code: string, failure?: Partial<DshLlmFailure>): DshLlmError {
  const error = new Error(message) as DshLlmError;
  (error as { code?: string }).code = code;
  (error as { failure?: DshLlmFailure }).failure = {
    message,
    code,
    ...(failure ?? {}),
  };
  error.name = 'LlmError';
  return error;
}

/** Advisory model entry. Source: dsh-llm/src/types.ts:317. */
export interface DshLlmModelInfo {
  readonly provider: string;
  readonly id: string;
  readonly name: string;
  readonly description?: string;
  readonly inputModalities?: readonly string[];
}

/** Exact-route model metadata. Source: dsh-llm/src/types.ts:386. */
export interface DshLlmResolvedModelInfo extends DshLlmModelInfo {
  readonly context?: { readonly contextWindow: number };
  readonly defaultMaxTokens?: number;
  readonly reasoning?: {
    readonly efforts: readonly { readonly id: string; readonly name: string }[];
    readonly defaultEffort?: string;
  };
  readonly systemPromptUpdate?: 'in-history';
}

/** Adapter-private replay envelope. Source: dsh-llm/src/types.ts:404. */
export interface DshReplayEnvelope {
  readonly response: unknown;
  readonly blocks?: readonly unknown[];
}

/** Prepared adapter call binding one generation. Source: dsh-llm/src/index.ts:189. */
export interface DshPreparedAdapterCall {
  readonly model: DshLlmResolvedModelInfo;
  readonly stream: (options: DshGenerateOptions) => AsyncIterable<DshStreamChunk>;
}

/**
 * Structural provider-wire adapter. Mirrors the abstract LlmAdapter surface
 * (dsh-llm/src/index.ts:203): `providerInfo`, `providerRetryPolicy`,
 * `resolveModel`, `prepareCall`, and `stream` are required because the real
 * runtime calls each of them unconditionally on the request path
 * (registration, call resolution, dispatch); `imageRequestPricing` is
 * required because the token meter resolves it through the serving adapter
 * without a default guard. `listModels` stays optional (on-demand catalog
 * reads only). The connector class implements this interface; the real
 * runtime accepts any structurally compatible instance via registerAdapter.
 */
export interface DshLlmAdapter {
  readonly providerInfo: (provider: string) => { readonly id: string; readonly name: string };
  readonly providerRetryPolicy: (provider: string) => unknown;
  readonly imageRequestPricing: (provider: string, model: string) => unknown;
  readonly resolveModel: (
    provider: string,
    model: string,
    signal?: AbortSignal,
  ) => Promise<DshLlmResolvedModelInfo>;
  readonly prepareCall: (
    provider: string,
    model: string,
    signal?: AbortSignal,
  ) => Promise<DshPreparedAdapterCall>;
  readonly stream: (options: DshGenerateOptions) => AsyncIterable<DshStreamChunk>;
}

/** Minimal Cordis host surface the connector touches. */
export interface DshHostContext {
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  readonly on: (event: string, handler: (...args: any[]) => any) => () => void;
  readonly llm: {
    readonly registerAdapter: (providers: string[], adapter: DshLlmAdapter) => () => void;
  };
}

/** Agent creation options. Source: dsh-agent/src/runtime-types.ts:26. */
export interface DshAgentOptions {
  readonly provider?: string;
  readonly model?: string;
  readonly reasoningEffort?: string;
  readonly maxTokens?: number;
}

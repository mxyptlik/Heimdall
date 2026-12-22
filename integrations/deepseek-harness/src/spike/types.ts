// T007 spike types. Minimal DSH surface needed to prove the prepare-before-log
// contract without importing private agent-loop internals at runtime. Each
// shape links to its authoritative source in the pinned checkout at ddefc45;
// the spike asserts by construction that real DSH waterfall signatures match.

/** Prompt assembly as seen by `system-prompt/assemble`. Source: dsh-system-prompt/src/index.ts:42-123. */
export interface PromptAssembly {
  readonly sections: { name: string; text: string }[];
  readonly contexts: { name: string; text: string }[];
  readonly tools: ToolSchema[];
  readonly variables: Record<string, string | undefined>;
}

/** Tool schema forwarded to the model. Source: dsh-llm/src/types.ts:447. */
export interface ToolSchema {
  readonly name: string;
  readonly description: string;
  readonly parameters: Record<string, unknown>;
}

/** LlmCallConfig as stored in EpochHeader. Source: dsh-llm/src/call-config.ts:23. */
export interface LlmCallConfig {
  readonly provider: string;
  readonly model: string;
  readonly reasoningEffort?: string;
  readonly maxTokens?: number;
}

/** GenerateOptions as passed to LlmAdapter.stream. Source: dsh-llm/src/types.ts:455. */
export interface GenerateOptions extends LlmCallConfig {
  readonly messages: { role: string; content: unknown[] }[];
  readonly tools?: ToolSchema[];
  readonly system?: string;
  readonly signal?: AbortSignal;
  readonly sessionId?: string;
}

/** StreamChunk minimal. Source: dsh-llm/src/types.ts:426. */
export type StreamChunk =
  | { type: 'block-start'; index: number; blockType: string }
  | { type: 'text-delta'; index: number; text: string }
  | { type: 'tool-call-delta'; index: number; id: string; name?: string; argumentsDelta: string }
  | { type: 'block-end'; index: number; block: unknown }
  | { type: 'usage'; usage: { inputTokens: number; outputTokens: number } }
  | { type: 'finish'; reason: { kind: string; failure?: { code: string; message: string } } };

/** LlmFailure as surfaced on agent/request-error. Source: dsh-llm/src/types.ts:40. */
export interface LlmFailure {
  readonly code: string;
  readonly message: string;
  readonly status?: number;
  readonly providerRetryAfterMs?: number;
}

/** Session durable header. Source: dsh-session/src/types.ts:232. */
export interface EpochHeader {
  readonly config: LlmCallConfig;
  readonly tools?: ToolSchema[];
}

/** Assistant message source. Source: dsh-session types. */
export interface AssistantMessageSource {
  readonly provider: string;
  readonly model: string;
  readonly replayState?: unknown;
}

/** Minimal agent handle. Source: dsh-agent/src/types.ts:12. */
export interface AgentHandle {
  readonly id: string;
  readonly session: SessionHandle;
  readonly ctx: CordisContext;
}

/** Minimal session handle. Source: dsh-session/src/index.ts. */
export interface SessionHandle {
  snapshotEvents(): SessionEvent[];
  requestHeader(): EpochHeader | undefined;
  requestContext(): { provider: string; model: string; contextWindow?: number } | undefined;
  deriveMessages(): unknown[];
}

export type SessionEvent =
  | { type: 'request/header'; data: { header: EpochHeader; reason: string } }
  | { type: 'request/context'; data: { provider: string; model: string; contextWindow?: number } }
  | { type: 'assistant/message'; data: { message: { source: AssistantMessageSource } } }
  | { type: 'assistant/attempt'; data: unknown }
  | { type: 'user/message'; data: unknown }
  | { type: 'system/message'; data: unknown }
  | { type: string; data: unknown };

/** Minimal cordis context with waterfall semantics. */
export interface CordisContext {
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  on(event: string, handler: (...args: any[]) => any): () => void;
  waterfall(scope: unknown, event: string, ...args: unknown[]): Promise<unknown>;
}

/** Tool presentation mode. Source: dsh-tools/src/index.ts:653. */
export type ToolPresentationMode = 'native' | 'ptc' | 'both';

/** Inbox pending lists. Source: dsh-agent/src/runtime-types.ts:48. */
export interface InboxState {
  readonly 'next-turn': unknown[];
  readonly 'next-step': unknown[];
}

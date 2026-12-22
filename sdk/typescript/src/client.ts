// Heimdall TypeScript SDK (T035). Typed client for route/invoke/tool/outcome/catalog.
// May import @heimdall/contracts only. Must never import server internals.

import type {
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
  InvocationResult,
} from '@heimdall/contracts';

export { SDK_VERSION, SDK_CONTRACTS_VERSION as CONTRACTS_VERSION } from './index.js';

/** Configuration for the Heimdall SDK client. */
export interface HeimdallClientConfig {
  /** Base URL of the Heimdall gateway (e.g., "https://api.heimdall.example.com"). */
  baseUrl: string;
  /** API key for authentication. */
  apiKey: string;
  /** Custom fetch implementation for testing or non-browser environments. */
  fetch?: typeof fetch;
  /** Default timeout in milliseconds for requests. */
  defaultTimeoutMs?: number;
  /** Default headers to include with every request. */
  defaultHeaders?: Record<string, string>;
}

/** Options for the route method. */
export interface RouteOptions {
  /** Abort signal for cancellation. */
  signal?: AbortSignal;
  /** Request timeout in milliseconds. */
  timeoutMs?: number;
}

/** Options for the invoke method. */
export interface InvokeOptions extends RouteOptions {
  /** Whether to use Server-Sent Events streaming (true) or JSON aggregation (false). */
  stream?: boolean;
  /** Idempotency key for duplicate-request recovery. */
  idempotencyKey?: string;
  /** Invoke a previously prepared route decision instead of a combined request. */
  preparedToken?: string;
}

/** Options for the tools/select method. */
export interface ToolSelectOptions extends RouteOptions {
  /** Tool selection catalog. */
  catalog: ToolDefinition[];
  /** Relevance scores for tool selection (0-1). */
  relevance?: Record<string, number>;
  /** Relevance threshold (default 0.5). */
  relevanceThreshold?: number;
  /** Token budget for tool definitions. */
  tokenBudget?: number;
  /** Whether selection is enabled. */
  enabled?: boolean;
}

/** Options for the outcomes method. */
export interface OutcomeOptions extends RouteOptions {
  /** Event key for deduplication. */
  eventKey: string;
  /** Outcome label. */
  label:
    | 'tests_passed'
    | 'tests_failed'
    | 'typecheck_passed'
    | 'typecheck_failed'
    | 'lint_passed'
    | 'lint_failed'
    | 'patch_accepted'
    | 'patch_rejected'
    | 'completed'
    | 'failed'
    | 'corrected';
  /** Arbitrary payload. */
  payload: Record<string, unknown>;
  /** Whether the caller consents to this data being used for training/aggregation. */
  consent?: boolean;
  /** Optional decision ID for attribution. */
  decisionId?: string;
  /** Optional attempt ID for attribution. */
  attemptId?: string;
}

/** Result of a successful SDK operation. */
export interface SdkResult<T> {
  ok: true;
  value: T;
}

/** Result of a failed SDK operation. */
export interface SdkError {
  ok: false;
  error: HeimdallError & { status: number };
}

/** Union of success and error results. */
export type SdkResponse<T> = SdkResult<T> | SdkError;

/** Stream chunk wrapper for async iteration. */
export interface SdkStreamChunk {
  event: StreamEvent;
  /** Raw event data for debugging. */
  raw: string;
}

/** Async iterator for stream events. */
export interface SdkStreamIterator extends AsyncIterator<SdkStreamChunk> {
  cancel(): Promise<void>;
}

/** Async iterable for stream events. */
export interface SdkStream extends AsyncIterable<SdkStreamChunk> {
  [Symbol.asyncIterator](): SdkStreamIterator;
  cancel(): Promise<void>;
}

/** Main Heimdall SDK client. */
export class HeimdallClient {
  private readonly baseUrl: string;
  private readonly apiKey: string;
  private readonly fetchImpl: typeof globalThis.fetch;
  private readonly defaultTimeoutMs: number;
  private readonly defaultHeaders: Record<string, string>;

  constructor(config: HeimdallClientConfig) {
    this.baseUrl = config.baseUrl.replace(/\/$/, '');
    this.apiKey = config.apiKey;
    this.fetchImpl = config.fetch ?? fetch;
    this.defaultTimeoutMs = config.defaultTimeoutMs ?? 30000;
    this.defaultHeaders = {
      'Content-Type': 'application/json',
      ...config.defaultHeaders,
    };
  }

  /**
   * Prepare a route (dry-run). Returns the selected candidate, tools, fallbacks, and routing state.
   * Does not invoke a completion provider.
   */
  async route(
    request: RouteRequest,
    options: RouteOptions = {},
  ): Promise<SdkResponse<RouteResult>> {
    return this.post<RouteRequest, RouteResult>('/v1/routes', request, options);
  }

  /**
   * Invoke a route (combined route + invoke) or a prepared route.
   * Returns an aggregated `InvocationResult` envelope when `stream` is false,
   * or an SSE `SdkStream` when `stream` is true.
   *
   * The aggregated envelope is NOT a `RouteResult`: its `status` is
   * `completed` or `interrupted`, and `interrupted` preserves a delivered
   * prefix that must never be presented as a successful completion.
   */
  async invoke(
    request: RouteRequest | undefined,
    options: InvokeOptions = {},
  ): Promise<SdkResponse<InvocationResult> | SdkStream> {
    const { stream = false, preparedToken, ...optionsRest } = options;
    if (request === undefined && preparedToken === undefined) {
      throw new Error('invoke requires either a RouteRequest or a preparedToken');
    }
    const body: Record<string, unknown> = preparedToken
      ? { preparedToken }
      : { routeRequest: request };

    if (optionsRest.idempotencyKey) {
      body.idempotencyKey = optionsRest.idempotencyKey;
    }

    if (stream) {
      return this.streamInvoke(body, optionsRest);
    }
    return this.post<Record<string, unknown>, InvocationResult>(
      '/v1/invocations',
      body,
      optionsRest,
    );
  }

  /**
   * Select tools without invoking a model.
   */
  async selectTools(options: ToolSelectOptions): Promise<
    SdkResponse<{
      selected: ToolDefinition[];
      omitted: { id: string; reason: string }[];
      schemaDigest: string;
    }>
  > {
    const body: Record<string, unknown> = {
      enabled: options.enabled ?? true,
      catalog: options.catalog,
      ...(options.relevance !== undefined && { relevance: options.relevance }),
      ...(options.relevanceThreshold !== undefined && {
        relevanceThreshold: options.relevanceThreshold,
      }),
      ...(options.tokenBudget !== undefined && { tokenBudget: options.tokenBudget }),
    };
    return this.post<
      Record<string, unknown>,
      {
        selected: ToolDefinition[];
        omitted: { id: string; reason: string }[];
        schemaDigest: string;
      }
    >('/v1/tools/select', body, options);
  }

  /**
   * Record an outcome feedback event.
   */
  async recordOutcome(
    options: OutcomeOptions,
  ): Promise<SdkResponse<{ eventKey: string; isNew: boolean }>> {
    return this.post<OutcomeOptions, { eventKey: string; isNew: boolean }>(
      '/v1/outcomes',
      {
        eventKey: options.eventKey,
        label: options.label,
        payload: options.payload,
        consent: options.consent ?? false,
        ...(options.decisionId && { decisionId: options.decisionId }),
        ...(options.attemptId && { attemptId: options.attemptId }),
      },
      options,
    );
  }

  /**
   * List available models/candidates.
   */
  async listModels(options: RouteOptions = {}): Promise<
    SdkResponse<{
      tenant: string;
      revision: string;
      records: CandidateProfile[];
      nextCursor?: string | null;
      total?: number;
    }>
  > {
    return this.get('/v1/models', options);
  }

  /**
   * Get health status.
   */
  async health(
    options: RouteOptions = {},
  ): Promise<SdkResponse<{ status: string; reason?: string }>> {
    return this.get('/health/ready', options);
  }

  /**
   * Internal POST helper.
   */
  private async post<Req, Res>(
    path: string,
    body: Req,
    options: RouteOptions,
  ): Promise<SdkResponse<Res>> {
    const timeoutMs = options.timeoutMs ?? this.defaultTimeoutMs;
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), timeoutMs);

    if (options.signal) {
      options.signal.addEventListener('abort', () => controller.abort(options.signal!.reason));
    }

    const headers = {
      ...this.defaultHeaders,
      Authorization: `Bearer ${this.apiKey}`,
    };

    try {
      const response = await this.fetchImpl(`${this.baseUrl}${path}`, {
        method: 'POST',
        headers,
        body: JSON.stringify(body),
        signal: controller.signal,
      });

      clearTimeout(timeout);

      if (!response.ok) {
        const errorBody = await response.json().catch(() => ({}));
        const err = errorBody as Record<string, unknown>;
        const errorObj = err?.error as Record<string, unknown> | undefined;
        return {
          ok: false,
          error: {
            code: ((errorObj?.code as string) ??
              'INVALID_REQUEST') as import('@heimdall/contracts').ErrorCode,
            message: (errorObj?.message as string) ?? `HTTP ${response.status}`,
            retryable: response.status >= 500,
            certainty: 'not_started' as const,
            status: response.status,
          },
        };
      }

      const data = (await response.json()) as Res;
      return { ok: true, value: data };
    } catch (error) {
      clearTimeout(timeout);
      if (error instanceof DOMException && error.name === 'AbortError') {
        return {
          ok: false,
          error: {
            code: 'CANCELLED',
            message: 'Request cancelled',
            retryable: false,
            certainty: 'not_started',
            status: 499,
          },
        };
      }
      if (
        error instanceof Error &&
        (error.name === 'TimeoutError' || error.name === 'AbortError')
      ) {
        return {
          ok: false,
          error: {
            code: 'DEADLINE_EXCEEDED',
            message: 'Request timed out',
            retryable: true,
            certainty: 'not_started',
            status: 504,
          },
        };
      }
      return {
        ok: false,
        error: {
          code: 'PROVIDER_UNAVAILABLE',
          message: error instanceof Error ? error.message : 'Network error',
          retryable: true,
          certainty: 'not_started',
          status: 502,
        },
      };
    }
  }

  /**
   * Internal GET helper.
   */
  private async get<Res>(path: string, options: RouteOptions): Promise<SdkResponse<Res>> {
    const timeoutMs = options.timeoutMs ?? this.defaultTimeoutMs;
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), timeoutMs);

    if (options.signal) {
      options.signal.addEventListener('abort', () => controller.abort(options.signal!.reason));
    }

    const headers = {
      ...this.defaultHeaders,
      Authorization: `Bearer ${this.apiKey}`,
    };

    try {
      const response = await this.fetchImpl(`${this.baseUrl}${path}`, {
        method: 'GET',
        headers,
        signal: controller.signal,
      });

      clearTimeout(timeout);

      if (!response.ok) {
        const errorBody = await response.json().catch(() => ({}));
        const err = errorBody as Record<string, unknown>;
        const errorObj = err?.error as Record<string, unknown> | undefined;
        return {
          ok: false,
          error: {
            code: ((errorObj?.code as string) ??
              'INVALID_REQUEST') as import('@heimdall/contracts').ErrorCode,
            message: (errorObj?.message as string) ?? `HTTP ${response.status}`,
            retryable: response.status >= 500,
            certainty: 'not_started' as const,
            status: response.status,
          },
        };
      }

      const data = (await response.json()) as Res;
      return { ok: true, value: data };
    } catch (error) {
      clearTimeout(timeout);
      if (error instanceof DOMException && error.name === 'AbortError') {
        return {
          ok: false,
          error: {
            code: 'CANCELLED',
            message: 'Request cancelled',
            retryable: false,
            certainty: 'not_started',
            status: 499,
          },
        };
      }
      if (
        error instanceof Error &&
        (error.name === 'TimeoutError' || error.name === 'AbortError')
      ) {
        return {
          ok: false,
          error: {
            code: 'DEADLINE_EXCEEDED',
            message: 'Request timed out',
            retryable: true,
            certainty: 'not_started',
            status: 504,
          },
        };
      }
      return {
        ok: false,
        error: {
          code: 'PROVIDER_UNAVAILABLE',
          message: error instanceof Error ? error.message : 'Network error',
          retryable: true,
          certainty: 'not_started',
          status: 502,
        },
      };
    }
  }

  /**
   * Streaming invocation via SSE.
   */
  private streamInvoke(body: Record<string, unknown>, options: InvokeOptions): SdkStream {
    const timeoutMs = options.timeoutMs ?? this.defaultTimeoutMs;
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), timeoutMs);

    if (options.signal) {
      options.signal.addEventListener('abort', () => controller.abort(options.signal!.reason));
    }

    const baseUrl = this.baseUrl;
    const apiKey = this.apiKey;
    const defaultHeaders = this.defaultHeaders;

    let reader: ReadableStreamDefaultReader<Uint8Array> | null = null;
    let cancelled = false;
    let finished = false;

    // Create an async iterator class
    class StreamIterator implements SdkStreamIterator {
      reader: ReadableStreamDefaultReader<Uint8Array> | null = null;
      decoder = new TextDecoder();
      buffer = '';
      cancelled = false;
      finished = false;
      controller: AbortController;
      timeout: ReturnType<typeof setTimeout>;
      baseUrl: string;
      apiKey: string;
      defaultHeaders: Record<string, string>;
      body: Record<string, unknown>;
      fetchImpl: typeof globalThis.fetch;

      constructor(
        reader: ReadableStreamDefaultReader<Uint8Array> | null,
        cancelled: boolean,
        finished: boolean,
        controller: AbortController,
        timeout: ReturnType<typeof setTimeout>,
        baseUrl: string,
        apiKey: string,
        defaultHeaders: Record<string, string>,
        body: Record<string, unknown>,
        fetchImpl: typeof globalThis.fetch,
      ) {
        this.reader = reader;
        this.cancelled = cancelled;
        this.finished = finished;
        this.controller = controller;
        this.timeout = timeout;
        this.baseUrl = baseUrl;
        this.apiKey = apiKey;
        this.defaultHeaders = defaultHeaders;
        this.body = body;
        this.fetchImpl = fetchImpl;
      }

      async next(): Promise<IteratorResult<SdkStreamChunk>> {
        if (this.cancelled || this.finished) {
          return { done: true, value: undefined as any };
        }

        // If we haven't started the request yet, make the request
        if (!this.reader) {
          const response = await this.fetchImpl(`${this.baseUrl}/v1/invocations`, {
            method: 'POST',
            headers: {
              ...this.defaultHeaders,
              Authorization: `Bearer ${this.apiKey}`,
              Accept: 'text/event-stream',
            },
            body: JSON.stringify(this.body),
            signal: this.controller.signal,
          });

          clearTimeout(this.timeout);

          if (!response.ok) {
            const errorBody = await response.json().catch(() => ({}));
            const err = errorBody as Record<string, unknown>;
            const errorObj = err?.error as Record<string, unknown> | undefined;
            const error: HeimdallError & { status: number } = {
              code: ((errorObj?.code as string) ??
                'PROVIDER_PROTOCOL_ERROR') as import('@heimdall/contracts').ErrorCode,
              message: (errorObj?.message as string) ?? `HTTP ${response.status}`,
              retryable: true,
              certainty: 'not_started' as import('@heimdall/contracts').ExecutionCertainty,
              status: response.status,
            };
            const errorEvent = {
              kind: 'error' as const,
              attempt: 'att_00000001',
              seq: 0,
              error,
            };
            this.finished = true;
            return { done: false, value: { event: errorEvent, raw: JSON.stringify({ error }) } };
          }

          this.reader = response.body!.getReader();
          this.decoder = new TextDecoder();
          this.buffer = '';
        }

        while (!this.cancelled && !this.finished) {
          // Drain complete buffered frames before reading more: a single
          // read may carry several SSE frames, and frames following a
          // yielded one must be retained in the buffer — never dropped —
          // for subsequent next() calls, including across stream end.
          const lines = this.buffer.split('\n');
          for (let i = 0; i < lines.length - 1; i++) {
            const trimmed = (lines[i] as string).trim();
            if (!trimmed || !trimmed.startsWith('data:')) continue;
            const data = trimmed.slice(5).trim();
            if (data === '[DONE]') {
              this.finished = true;
              this.buffer = lines.slice(i + 1).join('\n');
              return { done: true, value: undefined as any };
            }

            try {
              const event = JSON.parse(data);
              this.buffer = lines.slice(i + 1).join('\n');
              return { done: false, value: { event, raw: data } };
            } catch {
              // Skip malformed SSE frames, keep scanning the buffer.
              continue;
            }
          }
          // No event among the complete lines: retain only the trailing partial.
          this.buffer = lines[lines.length - 1] ?? '';

          const { done, value } = await this.reader.read();
          if (done) {
            this.finished = true;
            return { done: true, value: undefined as any };
          }

          this.buffer += this.decoder.decode(value, { stream: true });
        }

        return { done: true, value: undefined as any };
      }

      cancel() {
        this.cancelled = true;
        return Promise.resolve();
      }
    }

    const iterator = new StreamIterator(
      null,
      false,
      false,
      controller,
      timeout,
      baseUrl,
      apiKey,
      defaultHeaders,
      body,
      this.fetchImpl,
    );

    return {
      [Symbol.asyncIterator](): SdkStreamIterator {
        return iterator;
      },
      cancel(): Promise<void> {
        iterator.cancelled = true;
        if (timeout) clearTimeout(timeout);
        return Promise.resolve();
      },
    };
  }
}

/**
 * Create a Heimdall client with the given configuration.
 */
export function createHeimdallClient(config: HeimdallClientConfig): HeimdallClient {
  return new HeimdallClient(config);
}

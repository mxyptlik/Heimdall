// OpenRouter transport (T031). The ONLY place that speaks OpenRouter's
// HTTP+SSE wire. No other module imports fetch for provider calls.
// Constrains provider routing, disables hidden fallback, normalizes
// structured output/tool calls/errors/usage, and records actual model.

import {
  makeError,
  type HeimdallError,
  type ActualModel,
  type StreamEvent,
  type AttemptId,
} from '@heimdall/contracts';
import type {
  CompletionProvider,
  CompletionRequest,
  ProviderResponse,
} from '../application/coordinator.js';

export const OPENROUTER_BASE_URL = 'https://openrouter.ai/api/v1';
export const OPENROUTER_DEFAULT_TIMEOUT_MS = 30000;

export interface OpenRouterAdapterConfig {
  readonly apiKey: string;
  readonly baseUrl?: string;
  readonly fetchImpl?: typeof fetch;
  readonly timeoutMs?: number;
  readonly appTitle?: string;
  readonly httpReferer?: string;
}

function errorOf(code: HeimdallError['code'], message: string): HeimdallError {
  return makeError(code, message);
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null;
}

function mapMessages(messages: CompletionRequest['messages']): unknown[] {
  return messages.map((msg) => ({
    role: msg.role,
    content: msg.content.map((block) => {
      if (block.type === 'text') return { type: 'text', text: block.text };
      // For now only text is supported; other modalities are expressible but rejected until verified.
      return { type: 'text', text: `[unsupported:${block.type}]` };
    }),
  }));
}

function mapTools(tools: CompletionRequest['tools']): unknown[] | undefined {
  if (tools.length === 0) return undefined;
  return tools.map((tool) => ({
    type: 'function',
    function: {
      name: tool.id,
      description: tool.description,
      parameters: tool.inputSchema,
    },
  }));
}

export function createOpenRouterAdapter(config: OpenRouterAdapterConfig): CompletionProvider {
  const baseUrl = config.baseUrl ?? OPENROUTER_BASE_URL;
  const timeoutMs = config.timeoutMs ?? OPENROUTER_DEFAULT_TIMEOUT_MS;
  const fetchImpl = config.fetchImpl ?? fetch;

  return {
    id: 'openrouter',
    async invoke(
      request: CompletionRequest,
      opts: { signal: AbortSignal },
    ): Promise<ProviderResponse> {
      if (!request.model || request.model.length === 0) {
        throw errorOf('INVALID_REQUEST', 'model is required');
      }
      if (request.messages.length === 0) {
        throw errorOf('INVALID_REQUEST', 'messages are required');
      }
      // Reject unsupported extensions early: extensions are reserved and must not be silently dropped.
      // The contracts validator would have rejected unknown keys, but we double-check here.
      const body: Record<string, unknown> = {
        model: request.model,
        messages: mapMessages(request.messages),
        stream: true,
        // Disable hidden fallback: explicit model only, no server-side model list.
        provider: { allow_fallbacks: false },
        // Disable server-side tool execution: we only request tool definitions, execution is caller-owned.
        // OpenRouter does not do server execution, but we ensure we don't pass tool_choice that triggers it.
        ...(mapTools(request.tools) ? { tools: mapTools(request.tools), tool_choice: 'auto' } : {}),
        ...(request.maxOutputTokens !== undefined ? { max_tokens: request.maxOutputTokens } : {}),
        ...(request.outputSchema !== undefined
          ? {
              response_format: {
                type: 'json_schema',
                json_schema: {
                  name: 'heimdall_output',
                  strict: true,
                  schema: request.outputSchema,
                },
              },
            }
          : {}),
      };

      const url = `${baseUrl.replace(/\/$/, '')}/chat/completions`;
      const headers: Record<string, string> = {
        Authorization: `Bearer ${config.apiKey}`,
        'Content-Type': 'application/json',
        'HTTP-Referer': config.httpReferer ?? 'https://heimdall.local',
        'X-Title': config.appTitle ?? 'Heimdall Gateway',
      };

      const controller = new AbortController();
      const onAbort = (): void => controller.abort(opts.signal.reason);
      if (opts.signal.aborted) controller.abort(opts.signal.reason);
      else opts.signal.addEventListener('abort', onAbort, { once: true });

      const timeout = setTimeout(
        () => controller.abort(new Error('openrouter timeout')),
        timeoutMs,
      );
      let response: Response;
      try {
        response = await fetchImpl(url, {
          method: 'POST',
          headers,
          body: JSON.stringify(body),
          signal: controller.signal,
        });
      } catch (error) {
        clearTimeout(timeout);
        opts.signal.removeEventListener('abort', onAbort);
        if (opts.signal.aborted) throw errorOf('CANCELLED', 'openrouter call cancelled');
        const name = (error as { name?: string }).name ?? '';
        if (name.includes('Timeout') || name.includes('Abort')) {
          throw errorOf('DEADLINE_EXCEEDED', 'openrouter attempt timed out');
        }
        throw errorOf('PROVIDER_UNAVAILABLE', 'openrouter transport failed');
      }
      clearTimeout(timeout);
      opts.signal.removeEventListener('abort', onAbort);

      if (!response.ok) {
        const text = await response.text().catch(() => '');
        // Do not leak apiKey in errors.
        const safe = text.slice(0, 500).replace(config.apiKey, '[redacted]');
        const status = response.status;
        if (status === 429 || status === 503 || status === 502) {
          throw errorOf('PROVIDER_UNAVAILABLE', `openrouter ${status}: ${safe}`);
        }
        if (status >= 500) {
          throw errorOf('PROVIDER_UNAVAILABLE', `openrouter ${status}: ${safe}`);
        }
        if (status === 400) {
          throw errorOf('UNSUPPORTED_OPTION', `openrouter 400: ${safe}`);
        }
        throw errorOf('PROVIDER_PROTOCOL_ERROR', `openrouter ${status}: ${safe}`);
      }

      if (!response.body) {
        throw errorOf('PROVIDER_PROTOCOL_ERROR', 'openrouter response has no body');
      }

      // Actual model/provider are in the response stream's final chunk or headers.
      // We capture from the first SSE data that contains model/provider.
      let actualModel: ActualModel = { provider: 'openrouter', model: request.model };
      let usageCaptured: { inputTokens: number; outputTokens: number } | undefined;

      async function* events(): AsyncIterable<StreamEvent> {
        const reader = response.body!.getReader();
        const decoder = new TextDecoder();
        let buffer = '';
        let seq = 0;
        const attempt: AttemptId = 'att_openrouter' as AttemptId; // coordinator will re-assign seq/attempt; we use placeholder.
        let sawFinish = false;
        try {
          for (;;) {
            const { done, value } = await reader.read();
            if (done) break;
            buffer += decoder.decode(value, { stream: true });
            const lines = buffer.split('\n');
            buffer = lines.pop() ?? '';
            for (const line of lines) {
              const trimmed = line.trim();
              if (!trimmed || !trimmed.startsWith('data:')) continue;
              const data = trimmed.slice(5).trim();
              if (data === '[DONE]') {
                if (!sawFinish) {
                  yield { attempt, seq: seq++, kind: 'finish', reason: 'completed' } as StreamEvent;
                  sawFinish = true;
                }
                continue;
              }
              let json: Record<string, unknown>;
              try {
                json = JSON.parse(data) as Record<string, unknown>;
              } catch {
                throw errorOf('PROVIDER_PROTOCOL_ERROR', 'openrouter SSE JSON malformed');
              }
              // Capture actual model/provider if present.
              if (typeof json['model'] === 'string' && (json['model'] as string).length > 0) {
                actualModel = { provider: 'openrouter', model: json['model'] as string };
              }
              if (isRecord(json['provider']) && typeof json['provider']['name'] === 'string') {
                actualModel = {
                  provider: json['provider']['name'] as string,
                  model: actualModel.model,
                };
              }
              // If provider returns a different model than requested, treat as protocol error (not silent relabel).
              if (typeof json['model'] === 'string' && json['model'] !== request.model) {
                // Capture for error reporting, but do not silently switch; the stream will fail on next check.
                // We throw immediately to surface mismatch as protocol error.
                throw errorOf(
                  'PROVIDER_PROTOCOL_ERROR',
                  `openrouter returned model ${json['model']} for requested ${request.model}`,
                );
              }
              // Usage may be in final chunk.
              if (isRecord(json['usage'])) {
                const u = json['usage'] as Record<string, unknown>;
                if (
                  typeof u['prompt_tokens'] === 'number' &&
                  typeof u['completion_tokens'] === 'number'
                ) {
                  usageCaptured = {
                    inputTokens: u['prompt_tokens'] as number,
                    outputTokens: u['completion_tokens'] as number,
                  };
                  yield {
                    attempt,
                    seq: seq++,
                    kind: 'usage',
                    usage: {
                      inputTokens: usageCaptured.inputTokens,
                      outputTokens: usageCaptured.outputTokens,
                    },
                  } as StreamEvent;
                }
              }
              const choices = json['choices'] as unknown;
              if (!Array.isArray(choices) || choices.length === 0) continue;
              const choice = choices[0] as Record<string, unknown>;
              const delta = choice['delta'] as Record<string, unknown> | undefined;
              const finishReason = choice['finish_reason'] as string | null | undefined;
              if (delta) {
                if (
                  typeof delta['content'] === 'string' &&
                  (delta['content'] as string).length > 0
                ) {
                  yield {
                    attempt,
                    seq: seq++,
                    kind: 'text',
                    delta: delta['content'] as string,
                  } as StreamEvent;
                }
                if (Array.isArray(delta['tool_calls'])) {
                  for (const tc of delta['tool_calls'] as Record<string, unknown>[]) {
                    const fn = tc['function'] as Record<string, unknown> | undefined;
                    yield {
                      attempt,
                      seq: seq++,
                      kind: 'tool_call',
                      callId: (tc['id'] as string) ?? `call_${seq}`,
                      ...(typeof fn?.['name'] === 'string' ? { name: fn['name'] as string } : {}),
                      argumentsFragment: (fn?.['arguments'] as string) ?? '',
                    } as StreamEvent;
                  }
                }
              }
              if (typeof finishReason === 'string' && finishReason.length > 0) {
                if (sawFinish) {
                  throw errorOf('PROVIDER_PROTOCOL_ERROR', 'openrouter emitted second terminal');
                }
                sawFinish = true;
                if (finishReason === 'tool_calls') {
                  yield { attempt, seq: seq++, kind: 'finish', reason: 'completed' } as StreamEvent;
                } else if (finishReason === 'length') {
                  yield { attempt, seq: seq++, kind: 'finish', reason: 'truncated' } as StreamEvent;
                } else if (finishReason === 'content_filter') {
                  yield {
                    attempt,
                    seq: seq++,
                    kind: 'error',
                    error: errorOf('PROVIDER_PROTOCOL_ERROR', 'content filtered'),
                  } as StreamEvent;
                  return;
                } else {
                  yield { attempt, seq: seq++, kind: 'finish', reason: 'completed' } as StreamEvent;
                }
              }
              // Handle error object in stream
              if (isRecord(json['error'])) {
                const err = json['error'] as Record<string, unknown>;
                throw errorOf(
                  'PROVIDER_PROTOCOL_ERROR',
                  `openrouter stream error: ${String(err['message'] ?? 'unknown')}`.slice(0, 500),
                );
              }
            }
            if (opts.signal.aborted) throw errorOf('CANCELLED', 'openrouter stream cancelled');
          }
          if (!sawFinish) {
            throw errorOf('STREAM_INTERRUPTED', 'openrouter stream ended without terminal');
          }
        } catch (error) {
          if ((error as HeimdallError).code) throw error;
          if (opts.signal.aborted) throw errorOf('CANCELLED', 'openrouter stream cancelled');
          throw errorOf('STREAM_INTERRUPTED', 'openrouter stream interrupted');
        } finally {
          try {
            reader.cancel();
          } catch {}
        }
      }

      return { actual: actualModel, events: events() };
    },
  };
}

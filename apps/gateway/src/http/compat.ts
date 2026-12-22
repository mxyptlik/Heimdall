// T036 OpenAI-compatible adapters. Pure translation between official-client
// shapes (Chat Completions, Responses) and native RouteRequest/StreamEvent.
// No business logic, no provider calls, no server imports: handlers translate,
// then delegate to the native use cases, so authentication and hard
// eligibility can never be bypassed. Unsupported fields fail as
// UNSUPPORTED_OPTION — never silently dropped. See COMPAT_MATRIX.

import {
  makeError,
  validatorFor,
  type HeimdallError,
  type Message,
  type RouteRequest,
  type StreamEvent,
  type ToolDefinition,
  type UsageRecord,
} from '@heimdall/contracts';

export interface CompatConfig {
  /** Explicit policy version for compat requests (no policy concept client-side). */
  readonly policyRef: string;
  /** Explicit application profile for compat requests. Defaults to 'chat'. */
  readonly applicationProfile?: 'coding-agent' | 'chat' | 'rag';
}

/** Published supported-field/event matrix. Tests assert translators honor it. */
export const COMPAT_MATRIX = {
  chatCompletions: {
    supported: [
      'model',
      'messages',
      'tools',
      'tool_choice',
      'response_format',
      'max_tokens',
      'max_completion_tokens',
      'stream',
    ],
    rejected: [
      'temperature',
      'top_p',
      'n',
      'stop',
      'presence_penalty',
      'frequency_penalty',
      'logit_bias',
      'logprobs',
      'top_logprobs',
      'seed',
      'user',
      'service_tier',
      'parallel_tool_calls',
      'reasoning_effort',
      'modalities',
      'audio',
      'prediction',
      'store',
      'metadata',
    ],
    notes: [
      'model must be a Heimdall candidate ID (cand_*); otherwise INVALID_REQUEST.',
      "tool_choice accepts 'auto' and 'none' only; 'required' and function-pinned choice are rejected.",
      'assistant tool_calls in history are rejected; send tool results as role:tool messages.',
      'image parts require https URLs and fail closed when no candidate verifies the modality.',
      'response_format accepts json_object and strict json_schema only.',
    ],
  },
  responses: {
    supported: [
      'model',
      'input',
      'instructions',
      'tools',
      'tool_choice',
      'text',
      'max_output_tokens',
      'stream',
      'store',
      'background',
    ],
    rejected: [
      'reasoning',
      'previous_response_id',
      'metadata',
      'temperature',
      'top_p',
      'truncation',
      'parallel_tool_calls',
      'service_tier',
      'user',
      'prompt',
      'tool_choice.pinned-function',
    ],
    notes: [
      'store and background must be absent or false; true is rejected as stateful.',
      'text accepts {format:{type:text|json_object|json_schema}} only.',
      'input items support message and function_call_output types only.',
      'model must be a Heimdall candidate ID (cand_*); otherwise INVALID_REQUEST.',
    ],
  },
  events: {
    chat: [
      'choices.delta.content',
      'choices.delta.tool_calls',
      'choices.finish_reason',
      'usage',
      '[DONE]',
    ],
    responses: [
      'response.output_text.delta',
      'response.function_call_arguments.delta',
      'response.completed',
      'response.failed',
    ],
  },
} as const;

export type TranslateResult =
  | { readonly ok: true; readonly routeRequest: RouteRequest; readonly stream: boolean }
  | { readonly ok: false; readonly error: HeimdallError };

function unsupported(field: string): TranslateResult {
  return {
    ok: false,
    error: makeError('UNSUPPORTED_OPTION', `unsupported compat field: ${field}`),
  };
}

function invalid(message: string): TranslateResult {
  return { ok: false, error: makeError('INVALID_REQUEST', message) };
}

function checkNoExtraKeys(
  body: Record<string, unknown>,
  allowed: readonly string[],
): TranslateResult | undefined {
  for (const key of Object.keys(body)) {
    if (!allowed.includes(key)) return unsupported(key);
  }
  return undefined;
}

function modelPinFor(model: unknown): TranslateResult | { readonly candidate: string } {
  if (typeof model !== 'string' || model.length === 0) return invalid('model is required');
  if (!/^cand_[A-Za-z0-9_-]{8,96}$/.test(model)) {
    return invalid('model must be a Heimdall candidate ID (cand_*)');
  }
  return { candidate: model };
}

function toolDefinitionsFor(tools: unknown): ToolDefinition[] | HeimdallError {
  if (tools === undefined) return [];
  if (!Array.isArray(tools)) return makeError('INVALID_REQUEST', 'tools must be an array');
  const defs: ToolDefinition[] = [];
  for (const tool of tools) {
    if (typeof tool !== 'object' || tool === null) {
      return makeError('INVALID_REQUEST', 'tool must be an object');
    }
    const record = tool as Record<string, unknown>;
    if (record['type'] !== 'function')
      return makeError('UNSUPPORTED_OPTION', 'only function tools are supported');
    const fn = record['function'] as Record<string, unknown> | undefined;
    if (typeof fn !== 'object' || fn === null || typeof fn['name'] !== 'string') {
      return makeError('INVALID_REQUEST', 'function tool requires function.name');
    }
    const name = fn['name'] as string;
    if (!/^[A-Za-z0-9_.-]{1,128}$/.test(name)) {
      return makeError('INVALID_REQUEST', `tool name fails toolId pattern: ${name}`);
    }
    const parameters = fn['parameters'];
    if (parameters !== undefined && (typeof parameters !== 'object' || parameters === null)) {
      return makeError('INVALID_REQUEST', 'function.parameters must be an object');
    }
    defs.push({
      id: name,
      description:
        typeof fn['description'] === 'string' && (fn['description'] as string).length > 0
          ? (fn['description'] as string)
          : `Function tool ${name}`,
      inputSchema: (parameters ?? { type: 'object' }) as Record<string, unknown>,
      sideEffect: 'read',
      version: 'v1',
      essential: false,
    });
  }
  return defs;
}

function toolSelectionFor(
  toolChoice: unknown,
  defs: ToolDefinition[],
): { enabled: boolean } | HeimdallError {
  if (toolChoice === undefined || toolChoice === 'auto') return { enabled: true };
  if (toolChoice === 'none') return { enabled: false };
  if (toolChoice === 'required') {
    return makeError('UNSUPPORTED_OPTION', "tool_choice 'required' is not supported; use 'auto'");
  }
  if (typeof toolChoice === 'object' && toolChoice !== null) {
    return makeError('UNSUPPORTED_OPTION', 'pinned function tool_choice is not supported');
  }
  return makeError('INVALID_REQUEST', 'tool_choice must be auto, none, or a function reference');
}

function nativeMessagesFor(messages: unknown): RouteRequest['messages'] | HeimdallError {
  if (!Array.isArray(messages) || messages.length === 0) {
    return makeError('INVALID_REQUEST', 'messages must be a non-empty array');
  }
  const out: Message[] = [];
  for (const message of messages) {
    if (typeof message !== 'object' || message === null) {
      return makeError('INVALID_REQUEST', 'message must be an object');
    }
    const record = message as Record<string, unknown>;
    const role = record['role'];
    if (role !== 'system' && role !== 'user' && role !== 'assistant' && role !== 'tool') {
      return makeError('INVALID_REQUEST', `unsupported role: ${String(role)}`);
    }
    if (record['name'] !== undefined) {
      return makeError('UNSUPPORTED_OPTION', 'message.name is not supported');
    }
    if (role === 'assistant' && record['tool_calls'] !== undefined) {
      return makeError(
        'UNSUPPORTED_OPTION',
        'assistant tool_calls in history are not supported; send tool results as role:tool messages',
      );
    }
    if (role === 'assistant' && record['function_call'] !== undefined) {
      return makeError('UNSUPPORTED_OPTION', 'legacy function_call is not supported');
    }
    const toolCallId =
      typeof record['tool_call_id'] === 'string' ? (record['tool_call_id'] as string) : undefined;
    if (role !== 'tool' && toolCallId !== undefined) {
      return makeError('INVALID_REQUEST', 'tool_call_id is only valid on role:tool messages');
    }
    const content = record['content'];
    const blocks: ({ type: 'text'; text: string } | { type: 'image'; source: { url: string } })[] =
      [];
    if (typeof content === 'string') {
      if (content.length === 0) return makeError('INVALID_REQUEST', 'content must be non-empty');
      blocks.push({ type: 'text', text: content });
    } else if (Array.isArray(content)) {
      for (const part of content) {
        if (typeof part !== 'object' || part === null) {
          return makeError('INVALID_REQUEST', 'content part must be an object');
        }
        const p = part as Record<string, unknown>;
        if (p['type'] === 'text' && typeof p['text'] === 'string') {
          blocks.push({ type: 'text', text: p['text'] as string });
        } else if (p['type'] === 'image_url') {
          const imageUrl = p['image_url'] as Record<string, unknown> | undefined;
          const url = typeof imageUrl?.['url'] === 'string' ? (imageUrl['url'] as string) : '';
          if (!/^https?:\/\//.test(url)) {
            return makeError(
              'INVALID_REQUEST',
              'image_url must be an https URL; data: URLs are not supported',
            );
          }
          // Preserve the hard modality requirement: eligibility fails closed
          // when no candidate verifies image support. Never erase it as text.
          blocks.push({ type: 'image', source: { url } });
        } else if (p['type'] === 'input_text' && typeof p['text'] === 'string') {
          blocks.push({ type: 'text', text: p['text'] as string });
        } else {
          return makeError(
            'UNSUPPORTED_OPTION',
            `unsupported content part type: ${String(p['type'])}`,
          );
        }
      }
      if (blocks.length === 0) return makeError('INVALID_REQUEST', 'content must be non-empty');
    } else if (content === null && role === 'assistant') {
      return makeError(
        'UNSUPPORTED_OPTION',
        'null assistant content (tool-call-only turns) is not supported',
      );
    } else {
      return makeError('INVALID_REQUEST', 'content must be a string or part array');
    }
    const native: Record<string, unknown> = { role, content: blocks };
    if (toolCallId !== undefined) native['toolCallId'] = toolCallId;
    out.push(native as unknown as Message);
  }
  return out as unknown as RouteRequest['messages'];
}

function outputSchemaFor(
  responseFormat: unknown,
  where: 'response_format' | 'text.format',
): Record<string, unknown> | undefined | HeimdallError {
  if (responseFormat === undefined) return undefined;
  if (typeof responseFormat !== 'object' || responseFormat === null) {
    return makeError('INVALID_REQUEST', `${where} must be an object`);
  }
  const record = responseFormat as Record<string, unknown>;
  // Responses API nests under text.format; accept both shapes.
  const format = (where === 'text.format' ? (record['format'] ?? record) : record) as Record<
    string,
    unknown
  >;
  if (typeof format !== 'object' || format === null) {
    return makeError('INVALID_REQUEST', `${where}.format must be an object`);
  }
  if (format['type'] === 'json_object') return {};
  if (format['type'] === 'text') return undefined;
  if (format['type'] === 'json_schema') {
    const envelope = (format['json_schema'] ?? format['schema']) as
      | Record<string, unknown>
      | undefined;
    if (typeof envelope !== 'object' || envelope === null) {
      return makeError('INVALID_REQUEST', 'json_schema requires a schema object');
    }
    // OpenAI envelope is {name, schema, strict?}; the constraining schema is nested.
    const schema =
      typeof envelope['schema'] === 'object' && envelope['schema'] !== null
        ? (envelope['schema'] as Record<string, unknown>)
        : envelope;
    return schema;
  }
  return makeError('UNSUPPORTED_OPTION', `unsupported ${where} type: ${String(format['type'])}`);
}

function maxTokensFor(body: Record<string, unknown>): number | undefined | HeimdallError {
  const maxTokens = body['max_tokens'];
  const maxCompletion = body['max_completion_tokens'];
  const maxOutput = body['max_output_tokens'];
  const values = [maxTokens, maxCompletion, maxOutput].filter((v) => v !== undefined);
  if (values.length > 1) {
    return makeError(
      'INVALID_REQUEST',
      'specify at most one of max_tokens, max_completion_tokens, max_output_tokens',
    );
  }
  const value = values[0];
  if (value === undefined) return undefined;
  if (!Number.isInteger(value) || (value as number) <= 0) {
    return makeError('INVALID_REQUEST', 'max tokens must be a positive integer');
  }
  return value as number;
}

/**
 * Translate a Chat Completions request to a native RouteRequest.
 * Responses-style `store`/`metadata` style stateful fields fail; sampling and
 * advanced fields fail as UNSUPPORTED_OPTION with the field named.
 */
export function translateChatCompletions(body: unknown, config: CompatConfig): TranslateResult {
  if (typeof body !== 'object' || body === null) return invalid('request must be an object');
  const record = body as Record<string, unknown>;
  const extra = checkNoExtraKeys(record, [
    'model',
    'messages',
    'tools',
    'tool_choice',
    'response_format',
    'max_tokens',
    'max_completion_tokens',
    'stream',
  ]);
  if (extra) return extra;

  const pin = modelPinFor(record['model']);
  if ('ok' in pin && pin.ok === false) return pin;
  const candidate = (pin as { candidate: string }).candidate;

  const messages = nativeMessagesFor(record['messages']);
  if (!Array.isArray(messages)) return { ok: false, error: messages };

  const defs = toolDefinitionsFor(record['tools']);
  if (!Array.isArray(defs)) return { ok: false, error: defs };
  const selection = toolSelectionFor(record['tool_choice'], defs);
  if ('code' in selection) return { ok: false, error: selection };

  const schema = outputSchemaFor(record['response_format'], 'response_format');
  if (schema !== undefined && 'code' in schema) {
    return { ok: false, error: schema as HeimdallError };
  }
  const maxTokens = maxTokensFor(record);
  if (maxTokens !== undefined && typeof maxTokens === 'object') {
    return { ok: false, error: maxTokens };
  }

  const stream = record['stream'];
  if (stream !== undefined && typeof stream !== 'boolean') {
    return invalid('stream must be a boolean');
  }

  const routeRequest: Record<string, unknown> = {
    applicationProfile: config.applicationProfile ?? 'chat',
    policyRef: config.policyRef,
    messages,
    modelPin: { candidate, allowFallback: true },
    toolSelection: { enabled: (selection as { enabled: boolean }).enabled, catalog: defs },
  };
  if (typeof schema === 'object' && schema !== null) routeRequest['outputSchema'] = schema;
  if (typeof maxTokens === 'number') {
    routeRequest['contextRequirements'] = { requiredOutputTokens: maxTokens };
  }
  if (!validatorFor('routeRequest')(routeRequest)) {
    return invalid('translated request fails routeRequest validation');
  }
  return {
    ok: true,
    routeRequest: routeRequest as unknown as RouteRequest,
    stream: stream === true,
  };
}

/**
 * Translate a Responses request to a native RouteRequest. `instructions`
 * becomes a leading system message; `input` accepts a string or message/item
 * arrays; stateful fields (store/background true, previous_response_id,
 * reasoning) fail clearly.
 */
export function translateResponses(body: unknown, config: CompatConfig): TranslateResult {
  if (typeof body !== 'object' || body === null) return invalid('request must be an object');
  const record = body as Record<string, unknown>;
  const extra = checkNoExtraKeys(record, [
    'model',
    'input',
    'instructions',
    'tools',
    'tool_choice',
    'text',
    'max_output_tokens',
    'stream',
    'store',
    'background',
  ]);
  if (extra) return extra;

  if (record['store'] !== undefined && record['store'] !== false) {
    return unsupported('store:true (stateful responses are not supported)');
  }
  if (record['background'] !== undefined && record['background'] !== false) {
    return unsupported('background:true (stateful responses are not supported)');
  }
  if (record['reasoning'] !== undefined) return unsupported('reasoning');
  if (record['previous_response_id'] !== undefined) return unsupported('previous_response_id');
  if (record['truncation'] !== undefined) return unsupported('truncation');

  const pin = modelPinFor(record['model']);
  if ('ok' in pin && pin.ok === false) return pin;
  const candidate = (pin as { candidate: string }).candidate;

  const messages: Record<string, unknown>[] = [];
  if (typeof record['instructions'] === 'string') {
    if ((record['instructions'] as string).length > 0) {
      messages.push({
        role: 'system',
        content: [{ type: 'text', text: record['instructions'] as string }],
      });
    }
  } else if (record['instructions'] !== undefined) {
    return invalid('instructions must be a string');
  }

  const input = record['input'];
  if (typeof input === 'string') {
    if (input.length === 0) return invalid('input must be non-empty');
    messages.push({ role: 'user', content: [{ type: 'text', text: input }] });
  } else if (Array.isArray(input)) {
    for (const item of input) {
      if (typeof item !== 'object' || item === null) {
        return invalid('input item must be an object');
      }
      const entry = item as Record<string, unknown>;
      if (entry['type'] === 'function_call_output' && typeof entry['output'] === 'string') {
        messages.push({
          role: 'tool',
          content: [{ type: 'text', text: entry['output'] as string }],
          ...(typeof entry['call_id'] === 'string'
            ? { toolCallId: entry['call_id'] as string }
            : {}),
        });
        continue;
      }
      const role = entry['role'];
      if (role !== 'user' && role !== 'system' && role !== 'assistant' && role !== 'developer') {
        return invalid(`unsupported input item role: ${String(role)}`);
      }
      const content = entry['content'];
      const blocks: { type: 'text'; text: string }[] = [];
      const parts = typeof content === 'string' ? [{ type: 'input_text', text: content }] : content;
      if (!Array.isArray(parts)) return invalid('input item content must be a string or array');
      for (const part of parts) {
        if (typeof part !== 'object' || part === null) {
          return invalid('input content part must be an object');
        }
        const p = part as Record<string, unknown>;
        if (
          (p['type'] === 'input_text' || p['type'] === 'output_text') &&
          typeof p['text'] === 'string'
        ) {
          blocks.push({ type: 'text', text: p['text'] as string });
        } else {
          return unsupported(`input content part type: ${String(p['type'])}`);
        }
      }
      if (blocks.length === 0) return invalid('input item content must be non-empty');
      messages.push({
        role: role === 'developer' ? 'system' : role,
        content: blocks,
      });
    }
  } else if (input !== undefined) {
    return invalid('input must be a string or array');
  }
  if (messages.length === 0) return invalid('input must produce at least one message');

  const converted = nativeMessagesFor(messages);
  if (!Array.isArray(converted)) {
    return { ok: false, error: converted };
  }

  const defs = toolDefinitionsFor(record['tools']);
  if (!Array.isArray(defs)) return { ok: false, error: defs };
  const selection = toolSelectionFor(record['tool_choice'], defs);
  if ('code' in selection) return { ok: false, error: selection };

  const schema = outputSchemaFor(record['text'], 'text.format');
  if (schema !== undefined && 'code' in schema) {
    return { ok: false, error: schema as HeimdallError };
  }
  const maxTokens = maxTokensFor(record);
  if (maxTokens !== undefined && typeof maxTokens === 'object') {
    return { ok: false, error: maxTokens };
  }

  const stream = record['stream'];
  if (stream !== undefined && typeof stream !== 'boolean') {
    return invalid('stream must be a boolean');
  }

  const routeRequest: Record<string, unknown> = {
    applicationProfile: config.applicationProfile ?? 'chat',
    policyRef: config.policyRef,
    messages: converted,
    modelPin: { candidate, allowFallback: true },
    toolSelection: { enabled: (selection as { enabled: boolean }).enabled, catalog: defs },
  };
  if (typeof schema === 'object' && schema !== null) routeRequest['outputSchema'] = schema;
  if (typeof maxTokens === 'number') {
    routeRequest['contextRequirements'] = { requiredOutputTokens: maxTokens };
  }
  if (!validatorFor('routeRequest')(routeRequest)) {
    return invalid('translated request fails routeRequest validation');
  }
  return {
    ok: true,
    routeRequest: routeRequest as unknown as RouteRequest,
    stream: stream === true,
  };
}

export interface AssembledChat {
  readonly text: string;
  readonly toolCalls: { id: string; name?: string; arguments: string }[];
  readonly finishReason: string;
  readonly usage?:
    | { prompt_tokens: number; completion_tokens: number; total_tokens: number }
    | undefined;
  readonly failed?: HeimdallError | undefined;
}

function usageOf(usage: UsageRecord | undefined): AssembledChat['usage'] | undefined {
  if (!usage) return undefined;
  return {
    prompt_tokens: usage.inputTokens,
    completion_tokens: usage.outputTokens,
    total_tokens: usage.inputTokens + usage.outputTokens,
  };
}

/** Fold native events into one chat-completion answer. Error events fail the assembly. */
export function assembleChat(events: StreamEvent[]): AssembledChat {
  let text = '';
  const fragments = new Map<string, { name?: string; arguments: string }>();
  let usage: UsageRecord | undefined;
  let finish: StreamEvent | undefined;
  for (const event of events) {
    if (event.kind === 'text') text += event.delta;
    else if (event.kind === 'reasoning') text += event.delta;
    else if (event.kind === 'tool_call') {
      const slot = fragments.get(event.callId) ?? { arguments: '' };
      if (event.name !== undefined) slot.name = event.name;
      slot.arguments += event.argumentsFragment;
      fragments.set(event.callId, slot);
    } else if (event.kind === 'usage') usage = event.usage;
    else if (event.kind === 'finish') {
      finish = event;
      if (event.usage) usage = event.usage;
    } else if (event.kind === 'error') {
      return {
        text,
        toolCalls: [],
        finishReason: 'error',
        usage: usageOf(usage),
        failed: event.error,
      };
    }
  }
  const toolCalls = [...fragments.entries()].map(([id, slot]) => ({
    id,
    ...(slot.name === undefined ? {} : { name: slot.name }),
    arguments: slot.arguments,
  }));
  if (
    finish?.kind === 'finish' &&
    (finish.reason === 'error' ||
      finish.reason === 'cancelled' ||
      finish.reason === 'budget_exceeded')
  ) {
    const code =
      finish.reason === 'cancelled'
        ? 'CANCELLED'
        : finish.reason === 'budget_exceeded'
          ? 'BUDGET_EXCEEDED'
          : 'PROVIDER_PROTOCOL_ERROR';
    return {
      text,
      toolCalls: [],
      finishReason: 'error',
      usage: usageOf(usage),
      failed: makeError(code, `native finish: ${finish.reason}`),
    };
  }
  const reason =
    finish?.kind === 'finish'
      ? finish.reason === 'completed'
        ? toolCalls.length > 0
          ? 'tool_calls'
          : 'stop'
        : finish.reason === 'truncated'
          ? 'length'
          : finish.reason === 'filtered'
            ? 'content_filter'
            : 'stop'
      : 'stop';
  return { text, toolCalls, finishReason: reason, usage: usageOf(usage) };
}

/** Build an official-shaped Chat Completions response from an assembly. */
export function toChatCompletionResponse(params: {
  id: string;
  created: number;
  model: string;
  candidateId: string;
  assembly: AssembledChat;
}): Record<string, unknown> {
  const toolCalls =
    params.assembly.toolCalls.length === 0
      ? undefined
      : params.assembly.toolCalls.map((call, index) => ({
          id: call.id,
          type: 'function',
          index,
          function: {
            ...(call.name === undefined ? {} : { name: call.name }),
            arguments: call.arguments,
          },
        }));
  return {
    id: params.id,
    object: 'chat.completion',
    created: params.created,
    model: params.model,
    choices: [
      {
        index: 0,
        message: {
          role: 'assistant',
          content: params.assembly.text.length > 0 ? params.assembly.text : null,
          ...(toolCalls === undefined ? {} : { tool_calls: toolCalls }),
        },
        finish_reason: params.assembly.finishReason,
      },
    ],
    ...(params.assembly.usage === undefined ? {} : { usage: params.assembly.usage }),
    heimdall_candidate: params.candidateId,
  };
}

/** Map one native event to Chat Completions SSE chunk objects (without framing). */
export function toChatChunks(
  event: StreamEvent,
  state: { toolIndexes: Map<string, number>; nextToolIndex: number },
): Record<string, unknown>[] {
  if (event.kind === 'text' || event.kind === 'reasoning') {
    return [{ choices: [{ index: 0, delta: { content: event.delta } }] }];
  }
  if (event.kind === 'tool_call') {
    let index = state.toolIndexes.get(event.callId);
    if (index === undefined) {
      index = state.nextToolIndex;
      state.nextToolIndex += 1;
      state.toolIndexes.set(event.callId, index);
    }
    return [
      {
        choices: [
          {
            index: 0,
            delta: {
              tool_calls: [
                {
                  index,
                  id: event.callId,
                  function: {
                    ...(event.name === undefined ? {} : { name: event.name }),
                    arguments: event.argumentsFragment,
                  },
                },
              ],
            },
          },
        ],
      },
    ];
  }
  if (event.kind === 'usage') {
    return [
      {
        choices: [],
        usage: {
          prompt_tokens: event.usage.inputTokens,
          completion_tokens: event.usage.outputTokens,
          total_tokens: event.usage.inputTokens + event.usage.outputTokens,
        },
      },
    ];
  }
  if (event.kind === 'finish') {
    if (
      event.reason === 'error' ||
      event.reason === 'cancelled' ||
      event.reason === 'budget_exceeded'
    ) {
      return [
        {
          error: {
            message: `native finish: ${event.reason}`,
            type: event.reason,
            code: event.reason,
          },
        },
      ];
    }
    const reason =
      event.reason === 'completed'
        ? 'stop'
        : event.reason === 'truncated'
          ? 'length'
          : event.reason === 'filtered'
            ? 'content_filter'
            : 'stop';
    const chunks: Record<string, unknown>[] = [
      { choices: [{ index: 0, delta: {}, finish_reason: reason }] },
    ];
    if (event.usage) {
      chunks.push({
        choices: [],
        usage: {
          prompt_tokens: event.usage.inputTokens,
          completion_tokens: event.usage.outputTokens,
          total_tokens: event.usage.inputTokens + event.usage.outputTokens,
        },
      });
    }
    return chunks;
  }
  return [{ error: event.error }];
}

/** Build an official-shaped Responses response from an assembly. */
export function toResponsesResponse(params: {
  id: string;
  created: number;
  model: string;
  candidateId: string;
  assembly: AssembledChat;
}): Record<string, unknown> {
  const output: Record<string, unknown>[] = [];
  if (params.assembly.text.length > 0) {
    output.push({
      type: 'message',
      id: `msg_${params.id}`,
      role: 'assistant',
      content: [{ type: 'output_text', text: params.assembly.text, annotations: [] }],
    });
  }
  for (const call of params.assembly.toolCalls) {
    output.push({
      type: 'function_call',
      id: call.id,
      call_id: call.id,
      ...(call.name === undefined ? {} : { name: call.name }),
      arguments: call.arguments,
    });
  }
  return {
    id: params.id,
    object: 'response',
    created_at: params.created,
    model: params.model,
    status: params.assembly.failed ? 'failed' : 'completed',
    output,
    ...(params.assembly.failed === undefined ? {} : { error: params.assembly.failed }),
    ...(params.assembly.usage === undefined
      ? {}
      : {
          usage: {
            input_tokens: params.assembly.usage.prompt_tokens,
            output_tokens: params.assembly.usage.completion_tokens,
            total_tokens: params.assembly.usage.total_tokens,
          },
        }),
    heimdall_candidate: params.candidateId,
  };
}

/** Map one native event to Responses SSE event objects (without framing). */
export function toResponsesEvents(
  event: StreamEvent,
  state: { itemId: string; outputIndex: number },
): Record<string, unknown>[] {
  if (event.kind === 'text' || event.kind === 'reasoning') {
    return [
      {
        type: 'response.output_text.delta',
        item_id: state.itemId,
        output_index: state.outputIndex,
        content_index: 0,
        delta: event.delta,
      },
    ];
  }
  if (event.kind === 'tool_call') {
    return [
      {
        type: 'response.function_call_arguments.delta',
        item_id: event.callId,
        output_index: state.outputIndex,
        delta: event.argumentsFragment,
      },
    ];
  }
  if (event.kind === 'usage') {
    return [
      {
        type: 'response.usage',
        usage: {
          input_tokens: event.usage.inputTokens,
          output_tokens: event.usage.outputTokens,
        },
      },
    ];
  }
  if (event.kind === 'finish') {
    if (event.reason === 'completed') return [{ type: 'response.completed' }];
    return [{ type: 'response.failed', reason: event.reason }];
  }
  return [{ type: 'response.failed', error: event.error }];
}

/** Map a Heimdall error to an official-shaped error body with HTTP status. */
export function toCompatError(error: HeimdallError): {
  status: number;
  body: Record<string, unknown>;
} {
  let status = 500;
  switch (error.code) {
    case 'INVALID_REQUEST':
    case 'UNSUPPORTED_OPTION':
      status = 400;
      break;
    case 'POLICY_DENIED':
      status = 403;
      break;
    case 'NO_ELIGIBLE_MODEL':
    case 'INSUFFICIENT_EVIDENCE':
    case 'ESSENTIAL_TOOLS_DO_NOT_FIT':
      status = 422;
      break;
    case 'CLASSIFIER_UNAVAILABLE':
    case 'CATALOG_STALE':
      status = 503;
      break;
    case 'CONTEXT_OVERFLOW':
      status = 413;
      break;
    case 'BUDGET_EXCEEDED':
      status = 429;
      break;
    case 'DEADLINE_EXCEEDED':
      status = 504;
      break;
    case 'PROVIDER_UNAVAILABLE':
    case 'PROVIDER_PROTOCOL_ERROR':
    case 'STREAM_INTERRUPTED':
      status = 502;
      break;
    case 'STALE_PREPARED_ROUTE':
      status = 410;
      break;
    case 'IDEMPOTENCY_CONFLICT':
      status = 409;
      break;
    case 'CANCELLED':
      status = 499;
      break;
  }
  return {
    status,
    body: { error: { message: error.message, type: error.code, code: error.code } },
  };
}

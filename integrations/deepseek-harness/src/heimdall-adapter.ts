// Heimdall provider adapter for DeepSeek Harness (T037). Implements the
// structural LlmAdapter contract (dsh-llm/src/index.ts:203) against the real
// Heimdall gateway through @heimdall/sdk. No private agent-loop imports.
//
// Identity chain (never silently relabelled): the prepare step (routing.ts)
// stores decision.candidateId; agent/request routes provider/model to
// 'heimdall'/<candidateId>; resolveModel reports that candidate's actual
// catalog capabilities; stream() invokes with a strict pin to the prepared
// candidate, so the gateway fails loudly instead of switching. The assistant
// message source therefore always names the prepared candidate.

import type {
  HeimdallClient,
  SdkStream,
  SdkStreamChunk,
} from '@heimdall/sdk';
import type {
  Message,
  RouteRequest,
  RoutingState,
  StreamEvent,
  ToolDefinition,
} from '@heimdall/contracts';
import {
  dshLlmError,
  type DshGenerateOptions,
  type DshLlmFailure,
  type DshLlmResolvedModelInfo,
  type DshPreparedAdapterCall,
  type DshReasoningBlock,
  type DshStreamChunk,
  type DshTextBlock,
  type DshTokenUsage,
  type DshToolCallBlock,
  type DshToolResultBlock,
} from './dsh-types.js';
import { guardEmittedToolCall } from './tools.js';

export interface CandidateCapabilities {
  readonly candidateId: string;
  readonly providerFamily: string;
  readonly revision: string;
  readonly contextWindow: number;
  readonly inputModalities: readonly string[];
  readonly defaultMaxTokens?: number;
  readonly reasoningEfforts?: readonly { readonly id: string; readonly name: string }[];
}

/** Prepared decision handed from the prepare step to the adapter. */
export interface PreparedDecision {
  readonly candidateId: string;
  readonly decisionId: string;
  readonly routingState: RoutingState;
  readonly selectedToolIds: readonly string[];
  /** Ranked eligible fallbacks behind the primary, in order. */
  readonly fallbacks: readonly string[];
}

export interface HeimdallAdapterDeps {
  readonly client: HeimdallClient;
  readonly applicationProfile: 'coding-agent' | 'chat' | 'rag';
  readonly policyRef: string;
  /** Actual catalog capabilities for one candidate. Backed by SDK listModels in plugin.ts. */
  readonly capabilitiesFor: (candidateId: string) => Promise<CandidateCapabilities | undefined>;
  /**
   * Current prepared decision for the requesting session. The adapter only
   * sees options.sessionId, so decisions are keyed by session key (the same
   * key the prepare step stores under). Absent means prepare did not run.
   */
  readonly currentDecision: (sessionId: string | undefined) => PreparedDecision | undefined;
  /** Called once per stream when the first content commits. Feeds the recovery tracker. */
  readonly onFirstContent?: (sessionId: string | undefined) => void;
}

function heimdallFailure(code: string, message: string): DshLlmFailure {
  return { message, code };
}

function mapHeimdallError(error: { code: string; message: string }): DshLlmFailure {
  return { message: error.message, code: error.code };
}

function toUsage(usage: {
  inputTokens: number;
  outputTokens: number;
  cachedInputTokens?: number;
  reasoningTokens?: number;
}): DshTokenUsage {
  return {
    inputTokens: usage.inputTokens,
    outputTokens: usage.outputTokens,
    totalTokens: usage.inputTokens + usage.outputTokens,
    ...(usage.cachedInputTokens === undefined ? {} : { cacheReadTokens: usage.cachedInputTokens }),
    ...(usage.reasoningTokens === undefined ? {} : { reasoningTokens: usage.reasoningTokens }),
  };
}

/**
 * Map DSH conversation history to native messages. Text and prior tool
 * results map structurally; assistant reasoning and tool calls are projected
 * onto native modality content because the V1 contract carries no
 * reasoning/tool-call blocks:
 * - reasoning becomes text verbatim (content preserved exactly, same message);
 * - each tool call becomes its own assistant message carrying the raw
 *   arguments as text, correlated by the call id and name the schema allows.
 * Failing here instead would break every multi-step tool turn; silently
 * dropping would lose model-visible facts. Anything else still fails loudly.
 */
function mapMessages(messages: DshGenerateOptions['messages']): Message[] {
  const out: Message[] = [];
  for (const message of messages) {
    if (message.role === 'assistant') {
      const texts: { type: 'text'; text: string }[] = [];
      const flushTexts = (): void => {
        if (texts.length > 0) {
          out.push({ role: 'assistant', content: texts.splice(0) } as Message);
        }
      };
      for (const block of message.content) {
        if (block.type === 'text') {
          texts.push({ type: 'text', text: (block as DshTextBlock).text });
        } else if (block.type === 'reasoning') {
          texts.push({ type: 'text', text: (block as DshReasoningBlock).text });
        } else if (block.type === 'tool-call') {
          flushTexts();
          const call = block as DshToolCallBlock;
          out.push({
            role: 'assistant',
            content: [{ type: 'text', text: call.arguments.length > 0 ? call.arguments : '{}' }],
            toolCallId: call.id,
            name: call.name,
          } as Message);
        } else {
          throw dshLlmError(
            `unsupported content block type for Heimdall routing: ${block.type}`,
            'UNSUPPORTED_OPTION',
          );
        }
      }
      flushTexts();
      continue;
    }
    const blocks: { type: 'text'; text: string }[] = [];
    for (const block of message.content) {
      if (block.type === 'text') {
        blocks.push({ type: 'text', text: (block as DshTextBlock).text });
      } else if (block.type === 'tool-result') {
        // Prior tool results re-enter as tool-role messages correlated by call id.
        const result = block as DshToolResultBlock;
        const text = result.content
          .filter((part) => part.type === 'text')
          .map((part) => (part as { text: string }).text)
          .join('\n');
        out.push({
          role: 'tool',
          content: [{ type: 'text', text }],
          toolCallId: result.toolCallId,
        } as Message);
      } else {
        throw dshLlmError(
          `unsupported content block type for Heimdall routing: ${block.type}`,
          'UNSUPPORTED_OPTION',
        );
      }
    }
    if (blocks.length > 0) {
      out.push({ role: message.role, content: blocks } as Message);
    }
  }
  if (out.length === 0) throw dshLlmError('no routable message content', 'INVALID_ARGS');
  return out;
}

function mapTools(tools: DshGenerateOptions['tools']): ToolDefinition[] {
  return (tools ?? []).map((tool) => ({
    id: tool.name,
    description: tool.description.length > 0 ? tool.description : `Function tool ${tool.name}`,
    inputSchema: tool.parameters,
    // DSH schemas carry no side-effect class; Heimdall requires one. 'read'
    // is the conservative default and is documented in the connector README.
    sideEffect: 'read' as const,
    version: 'v1',
    essential: false,
  }));
}

export class HeimdallAdapter {
  private readonly deps: HeimdallAdapterDeps;

  constructor(deps: HeimdallAdapterDeps) {
    this.deps = deps;
  }

  providerInfo(provider: string): { readonly id: string; readonly name: string } {
    return { id: provider, name: 'Heimdall Gateway' };
  }

  /**
   * No adapter-owned retry policy: the serving registration captures the
   * normal llm-retry defaults. Same-candidate transients stay with llm-retry
   * when the connector delegates; cross-candidate fallback is owned at
   * `agent/request-error` (T039). Must exist at runtime: the real
   * `registerAdapter` calls it unconditionally during route preparation, so a
   * missing method fails loader boot (proven by the T040 probe).
   */
  providerRetryPolicy(_provider: string): unknown {
    return undefined;
  }

  /**
   * No image pricing: the text-only route declares none, so the token meter
   * falls back to its neutral estimate. Must exist at runtime: the meter
   * resolves pricing through the serving adapter without a default guard, so
   * a missing method throws on the first measured request.
   */
  imageRequestPricing(_provider: string, _model: string): unknown {
    return undefined;
  }

  async resolveModel(
    provider: string,
    model: string,
    _signal?: AbortSignal,
  ): Promise<DshLlmResolvedModelInfo> {
    const capabilities = await this.deps.capabilitiesFor(model);
    if (!capabilities) {
      throw dshLlmError(`unknown Heimdall candidate: ${model}`, 'HEIMDALL_UNKNOWN_CANDIDATE');
    }
    return {
      provider,
      id: model,
      name: `${capabilities.providerFamily}/${model}`,
      inputModalities: [...capabilities.inputModalities],
      context: { contextWindow: capabilities.contextWindow },
      ...(capabilities.defaultMaxTokens === undefined
        ? {}
        : { defaultMaxTokens: capabilities.defaultMaxTokens }),
      ...(capabilities.reasoningEfforts === undefined
        ? {}
        : {
            reasoning: {
              efforts: capabilities.reasoningEfforts.map((effort) => ({ ...effort })),
            },
          }),
    };
  }

  async prepareCall(
    provider: string,
    model: string,
    signal?: AbortSignal,
  ): Promise<DshPreparedAdapterCall> {
    const resolved = await this.resolveModel(provider, model, signal);
    return { model: resolved, stream: (options) => this.stream(options) };
  }

  async *stream(options: DshGenerateOptions): AsyncIterable<DshStreamChunk> {
    if (options.purpose !== undefined) {
      // Auxiliary model calls (compaction summaries, session titles) are
      // DSH-owned flows with their own budgets and prompts. Serving them
      // under a routing decision made for the conversation would misroute
      // and misattribute: decline loudly instead of guessing.
      throw dshLlmError(
        `auxiliary model call purpose is not served by the Heimdall adapter: ${options.purpose}`,
        'UNSUPPORTED_OPTION',
      );
    }
    if (options.stop !== undefined && options.stop.length > 0) {
      throw dshLlmError(
        'GenerateOptions.stop is not supported by the Heimdall adapter',
        'UNSUPPORTED_OPTION',
      );
    }
    if (options.temperature !== undefined) {
      throw dshLlmError(
        'GenerateOptions.temperature is not supported by the Heimdall adapter',
        'UNSUPPORTED_OPTION',
      );
    }
    const decision = this.deps.currentDecision(options.sessionId);
    if (!decision) {
      throw dshLlmError(
        'no prepared Heimdall decision: install prepare-before-log routing before streaming',
        'INVARIANT',
      );
    }

    const messages = mapMessages(options.messages);
    if (options.system !== undefined && options.system.length > 0) {
      messages.unshift({ role: 'system', content: [{ type: 'text', text: options.system }] } as Message);
    }
    const request: RouteRequest = {
      applicationProfile: this.deps.applicationProfile,
      policyRef: this.deps.policyRef as RouteRequest['policyRef'],
      messages: messages as RouteRequest['messages'],
      toolSelection: { enabled: true, catalog: mapTools(options.tools) },
      routingState: decision.routingState,
      // Strict pin: the gateway fails loudly instead of silently switching
      // away from the prepared candidate. Identity is enforced, not assumed.
      modelPin: { candidate: decision.candidateId as never, allowFallback: false },
      ...(options.maxTokens === undefined
        ? {}
        : { contextRequirements: { requiredOutputTokens: options.maxTokens } }),
    };

    const response = await this.deps.client.invoke(request, {
      stream: true,
      ...(options.signal === undefined ? {} : { signal: options.signal }),
    });
    if (!isSdkStream(response)) {
      if (response.ok === false) {
        // JSON failure before streaming: surface in-band so the loop logs a
        // terminal attempt and recovery policy applies uniformly.
        yield {
          type: 'finish',
          reason: { kind: 'error', failure: mapHeimdallError(response.error) },
          replayState: { response: { candidateId: decision.candidateId, decisionId: decision.decisionId } },
        };
        return;
      }
      throw dshLlmError('Heimdall invoke returned JSON for a stream request', 'INVARIANT');
    }

    yield* this.translateStream(response, decision, options.signal, options.sessionId);
  }

  private async *translateStream(
    stream: SdkStream,
    decision: PreparedDecision,
    signal: AbortSignal | undefined,
    sessionId: string | undefined,
  ): AsyncIterable<DshStreamChunk> {
    let textIndex: number | undefined;
    let reasoningIndex: number | undefined;
    const toolIndexes = new Map<string, number>();
    const toolNames = new Map<string, string>();
    const toolArguments: string[] = [];
    let textAccum = '';
    let reasoningAccum = '';
    let nextIndex = 0;
    let pendingUsage: DshTokenUsage | undefined;
    let toolCallsEmitted = false;
    let firstContentSignalled = false;

    const finishWith = function* (reason: DshStreamChunk): Iterable<DshStreamChunk> {
      if (pendingUsage !== undefined) {
        yield { type: 'usage', usage: pendingUsage };
        pendingUsage = undefined;
      }
      yield reason;
    };

    const iterator = stream[Symbol.asyncIterator]();
    let seenEvents = 0;
    for (;;) {
      const next = await iterator.next();
      if (next.done) break;
      seenEvents += 1;
      const event = (next.value as SdkStreamChunk).event as StreamEvent;
      if (event.kind === 'text' || event.kind === 'reasoning') {
        if (!firstContentSignalled) {
          firstContentSignalled = true;
          this.deps.onFirstContent?.(sessionId);
        }
        let index: number;
        if (event.kind === 'text') {
          if (textIndex === undefined) {
            textIndex = nextIndex;
            nextIndex += 1;
            yield { type: 'block-start', index: textIndex, blockType: 'text' };
          }
          index = textIndex;
          textAccum += event.delta;
        } else {
          if (reasoningIndex === undefined) {
            reasoningIndex = nextIndex;
            nextIndex += 1;
            yield { type: 'block-start', index: reasoningIndex, blockType: 'reasoning' };
          }
          index = reasoningIndex;
          reasoningAccum += event.delta;
        }
        yield event.kind === 'text'
          ? { type: 'text-delta', index, text: event.delta }
          : { type: 'reasoning-delta', index, text: event.delta };
      } else if (event.kind === 'tool_call') {
        if (!firstContentSignalled) {
          firstContentSignalled = true;
          this.deps.onFirstContent?.(sessionId);
        }
        let index = toolIndexes.get(event.callId);
        if (index === undefined) {
          index = nextIndex;
          nextIndex += 1;
          toolIndexes.set(event.callId, index);
          toolArguments[index] = '';
          yield { type: 'block-start', index, blockType: 'tool-call' };
        }
        // Generated names outside the selected set never reach DSH
        // execution: fail loudly instead of forwarding them.
        if (event.name !== undefined) {
          guardEmittedToolCall(event.name, decision.selectedToolIds);
          toolNames.set(event.callId, event.name);
        }
        toolArguments[index] = `${toolArguments[index] ?? ''}${event.argumentsFragment}`;
        yield {
          type: 'tool-call-delta',
          index,
          id: event.callId,
          ...(toolNames.get(event.callId) === undefined
            ? {}
            : { name: toolNames.get(event.callId) as string }),
          argumentsDelta: event.argumentsFragment,
        };
      } else if (event.kind === 'usage') {
        // Hold usage and flush before the terminal finish: usage-before-finish ordering.
        pendingUsage = toUsage(event.usage);
      } else if (event.kind === 'finish') {
        // Close open blocks before the terminal event. block-end is
        // authoritative in the harness assembler, so it carries the assembled
        // content — never an empty placeholder that would clobber the deltas.
        if (textIndex !== undefined) {
          yield { type: 'block-end', index: textIndex, block: { type: 'text', text: textAccum } };
          textIndex = undefined;
        }
        if (reasoningIndex !== undefined) {
          yield {
            type: 'block-end',
            index: reasoningIndex,
            block: { type: 'reasoning', text: reasoningAccum },
          };
          reasoningIndex = undefined;
        }
        for (const [callId, index] of toolIndexes) {
          toolCallsEmitted = toolCallsEmitted || true;
          const name = toolNames.get(callId) ?? '';
          guardEmittedToolCall(name, decision.selectedToolIds);
          yield {
            type: 'block-end',
            index,
            block: {
              type: 'tool-call',
              id: callId,
              name,
              arguments: toolArguments[index] ?? '',
            },
          };
        }
        toolIndexes.clear();
        const replayState = {
          response: { candidateId: decision.candidateId, decisionId: decision.decisionId },
        };
        if (event.reason === 'completed') {
          yield* finishWith({
            type: 'finish',
            reason: toolCallsEmitted ? { kind: 'tool-calls' } : { kind: 'stop' },
            replayState,
          });
        } else if (event.reason === 'truncated') {
          yield* finishWith({ type: 'finish', reason: { kind: 'max-tokens' }, replayState });
        } else if (event.reason === 'filtered') {
          yield* finishWith({
            type: 'finish',
            reason: { kind: 'error', failure: heimdallFailure('PROVIDER_FILTERED', 'content filtered') },
            replayState,
          });
        } else {
          yield* finishWith({
            type: 'finish',
            reason: { kind: 'error', failure: heimdallFailure('PROVIDER_ERROR', `Heimdall finish: ${event.reason}`) },
            replayState,
          });
        }
        return;
      } else if (event.kind === 'error') {
        // Terminal Heimdall error, pre- or post-commit: close open blocks
        // with their assembled content, then interrupt in-band. The loop logs
        // the attempt with the delivered prefix; the connector never retries
        // or splices here.
        if (textIndex !== undefined) {
          yield { type: 'block-end', index: textIndex, block: { type: 'text', text: textAccum } };
          textIndex = undefined;
        }
        if (reasoningIndex !== undefined) {
          yield {
            type: 'block-end',
            index: reasoningIndex,
            block: { type: 'reasoning', text: reasoningAccum },
          };
          reasoningIndex = undefined;
        }
        for (const [callId, index] of toolIndexes) {
          const name = toolNames.get(callId) ?? '';
          guardEmittedToolCall(name, decision.selectedToolIds);
          yield {
            type: 'block-end',
            index,
            block: {
              type: 'tool-call',
              id: callId,
              name,
              arguments: toolArguments[index] ?? '',
            },
          };
        }
        toolIndexes.clear();
        yield* finishWith({
          type: 'finish',
          reason: { kind: 'error', failure: mapHeimdallError(event.error) },
          replayState: { response: { candidateId: decision.candidateId, decisionId: decision.decisionId } },
        });
        return;
      }
    }
    if (seenEvents === 0 && signal?.aborted !== true) {
      // A terminal stop with zero output ends the turn with nothing to act
      // on: classify it as a retry-safe degenerate completion, matching the
      // harness EMPTY_RESPONSE convention.
      yield {
        type: 'finish',
        reason: { kind: 'error', failure: heimdallFailure('EMPTY_RESPONSE', 'empty response') },
        replayState: { response: { candidateId: decision.candidateId, decisionId: decision.decisionId } },
      };
    }
  }
}

function isSdkStream(response: unknown): response is SdkStream {
  return (
    typeof response === 'object' &&
    response !== null &&
    Symbol.asyncIterator in (response as Record<string, unknown>)
  );
}

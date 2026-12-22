// T036 unit tests. Pure translation between official-client shapes and
// native RouteRequest/StreamEvent. No server, no provider, no credentials.

import { describe, expect, it } from 'vitest';
import { validatorFor, type StreamEvent } from '@heimdall/contracts';
import {
  COMPAT_MATRIX,
  assembleChat,
  toChatChunks,
  toChatCompletionResponse,
  toCompatError,
  toResponsesEvents,
  toResponsesResponse,
  translateChatCompletions,
  translateResponses,
} from '../src/http/compat.js';

const CONFIG = { policyRef: 'pol_test000001', applicationProfile: 'chat' } as const;
const MODEL = 'cand_chat00000001';

function chatFixture(overrides: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    model: MODEL,
    messages: [{ role: 'user', content: 'Explain recursion in one sentence.' }],
    ...overrides,
  };
}

function responsesFixture(overrides: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    model: MODEL,
    input: 'Explain recursion in one sentence.',
    ...overrides,
  };
}

function textEvents(text: string): StreamEvent[] {
  return [
    { attempt: 'att_test000001', seq: 0, kind: 'text', delta: text },
    { attempt: 'att_test000001', seq: 1, kind: 'finish', reason: 'completed' },
  ] as StreamEvent[];
}

describe('compat matrix', () => {
  it('publishes the fields translators actually enforce', () => {
    for (const field of COMPAT_MATRIX.chatCompletions.rejected) {
      const body = { ...chatFixture(), [field]: field === 'store' ? true : 'x' };
      const result = translateChatCompletions(body, { ...CONFIG });
      expect(result.ok, field).toBe(false);
    }
    for (const field of COMPAT_MATRIX.responses.rejected) {
      if (field === 'tool_choice.pinned-function') continue;
      const name = field as string;
      const body = {
        ...responsesFixture(),
        [field]: name === 'store' || name === 'background' ? true : 'x',
      };
      const result = translateResponses(body, { ...CONFIG });
      expect(result.ok, field).toBe(false);
    }
  });
});

describe('chat completions translation', () => {
  it('translates an official-shaped request to a valid native route request', () => {
    const result = translateChatCompletions(
      chatFixture({
        tools: [
          {
            type: 'function',
            function: {
              name: 'search',
              description: 'Search docs',
              parameters: { type: 'object', properties: { q: { type: 'string' } } },
            },
          },
        ],
        tool_choice: 'auto',
        response_format: { type: 'json_object' },
        max_tokens: 100,
      }),
      { ...CONFIG },
    );
    expect(result.ok).toBe(true);
    if (!result.ok) return;
    expect(result.stream).toBe(false);
    expect(result.routeRequest.modelPin).toEqual({ candidate: MODEL, allowFallback: true });
    expect(result.routeRequest.applicationProfile).toBe('chat');
    expect(result.routeRequest.policyRef).toBe('pol_test000001');
    expect(result.routeRequest.toolSelection).toMatchObject({ enabled: true });
    expect(result.routeRequest.contextRequirements).toEqual({ requiredOutputTokens: 100 });
    expect(validatorFor('routeRequest')(result.routeRequest)).toBe(true);
  });

  it('maps string, part-array, and tool messages', () => {
    const result = translateChatCompletions(
      chatFixture({
        messages: [
          { role: 'system', content: 'You are helpful.' },
          {
            role: 'user',
            content: [
              { type: 'text', text: 'Look at this' },
              { type: 'image_url', image_url: { url: 'https://example.com/a.png' } },
            ],
          },
          { role: 'tool', content: 'result text', tool_call_id: 'call_1' },
        ],
      }),
      { ...CONFIG },
    );
    expect(result.ok).toBe(true);
    if (!result.ok) return;
    expect(result.routeRequest.messages).toHaveLength(3);
    expect(result.routeRequest.messages[2]).toMatchObject({ role: 'tool', toolCallId: 'call_1' });
    expect(validatorFor('routeRequest')(result.routeRequest)).toBe(true);
  });

  it('rejects unknown models, tool-call history, data URLs, and pinned choice', () => {
    expect(translateChatCompletions(chatFixture({ model: 'gpt-4o' }), { ...CONFIG }).ok).toBe(
      false,
    );
    expect(translateChatCompletions({ ...chatFixture(), model: undefined }, { ...CONFIG }).ok).toBe(
      false,
    );
    expect(
      translateChatCompletions(
        chatFixture({ messages: [{ role: 'assistant', content: null, tool_calls: [] }] }),
        { ...CONFIG },
      ).ok,
    ).toBe(false);
    expect(
      translateChatCompletions(
        chatFixture({
          messages: [
            {
              role: 'user',
              content: [{ type: 'image_url', image_url: { url: 'data:image/png;base64,xx' } }],
            },
          ],
        }),
        { ...CONFIG },
      ).ok,
    ).toBe(false);
    expect(
      translateChatCompletions(chatFixture({ tool_choice: 'required' }), { ...CONFIG }).ok,
    ).toBe(false);
    expect(
      translateChatCompletions(
        chatFixture({ tool_choice: { type: 'function', function: { name: 'search' } } }),
        { ...CONFIG },
      ).ok,
    ).toBe(false);
    expect(translateChatCompletions(chatFixture({ stream: 'yes' }), { ...CONFIG }).ok).toBe(false);
    expect(
      translateChatCompletions(chatFixture({ max_tokens: 10, max_completion_tokens: 10 }), {
        ...CONFIG,
      }).ok,
    ).toBe(false);
  });

  it('accepts none choice and strict json_schema', () => {
    const result = translateChatCompletions(
      chatFixture({
        tool_choice: 'none',
        response_format: {
          type: 'json_schema',
          json_schema: { name: 'answer', schema: { type: 'object' } },
        },
      }),
      { ...CONFIG },
    );
    expect(result.ok).toBe(true);
    if (!result.ok) return;
    expect(result.routeRequest.toolSelection).toMatchObject({ enabled: false });
    expect(result.routeRequest.outputSchema).toEqual({ type: 'object' });
  });
});

describe('responses translation', () => {
  it('translates string input with instructions to system + user messages', () => {
    const result = translateResponses(
      responsesFixture({ instructions: 'Be concise.', max_output_tokens: 50 }),
      { ...CONFIG },
    );
    expect(result.ok).toBe(true);
    if (!result.ok) return;
    expect(result.routeRequest.messages.map((m) => m.role)).toEqual(['system', 'user']);
    expect(result.routeRequest.contextRequirements).toEqual({ requiredOutputTokens: 50 });
    expect(validatorFor('routeRequest')(result.routeRequest)).toBe(true);
  });

  it('maps developer role and function_call_output items', () => {
    const result = translateResponses(
      responsesFixture({
        input: [
          { type: 'message', role: 'developer', content: [{ type: 'input_text', text: 'sys' }] },
          { type: 'message', role: 'user', content: [{ type: 'input_text', text: 'hi' }] },
          { type: 'function_call_output', call_id: 'call_1', output: 'ok' },
        ],
      }),
      { ...CONFIG },
    );
    expect(result.ok).toBe(true);
    if (!result.ok) return;
    expect(result.routeRequest.messages.map((m) => m.role)).toEqual(['system', 'user', 'tool']);
    expect(validatorFor('routeRequest')(result.routeRequest)).toBe(true);
  });

  it('rejects stateful behavior and reasoning', () => {
    expect(translateResponses(responsesFixture({ store: true }), { ...CONFIG }).ok).toBe(false);
    expect(translateResponses(responsesFixture({ background: true }), { ...CONFIG }).ok).toBe(
      false,
    );
    expect(
      translateResponses(responsesFixture({ reasoning: { effort: 'low' } }), { ...CONFIG }).ok,
    ).toBe(false);
    expect(
      translateResponses(responsesFixture({ previous_response_id: 'resp_1' }), { ...CONFIG }).ok,
    ).toBe(false);
    expect(translateResponses(responsesFixture({ input: '' }), { ...CONFIG }).ok).toBe(false);
    expect(translateResponses(responsesFixture({ store: false }), { ...CONFIG }).ok).toBe(true);
  });
});

describe('native outcome equivalence', () => {
  it('chat and responses fixtures over the same text produce the same native messages', () => {
    const chat = translateChatCompletions(
      chatFixture({ messages: [{ role: 'user', content: 'same text' }] }),
      { ...CONFIG },
    );
    const responses = translateResponses(responsesFixture({ input: 'same text' }), { ...CONFIG });
    expect(chat.ok && responses.ok).toBe(true);
    if (!chat.ok || !responses.ok) return;
    expect(chat.routeRequest.messages).toEqual(responses.routeRequest.messages);
  });
});

describe('assembly and chunk mapping', () => {
  it('assembles text, tool fragments, usage, and stop finish', () => {
    const events = [
      { attempt: 'att_test000001', seq: 0, kind: 'text', delta: 'Hi' },
      {
        attempt: 'att_test000001',
        seq: 1,
        kind: 'tool_call',
        callId: 'call_1',
        name: 'search',
        argumentsFragment: '{"q":',
      },
      {
        attempt: 'att_test000001',
        seq: 2,
        kind: 'tool_call',
        callId: 'call_1',
        argumentsFragment: '"x"}',
      },
      {
        attempt: 'att_test000001',
        seq: 3,
        kind: 'usage',
        usage: { inputTokens: 10, outputTokens: 5 },
      },
      { attempt: 'att_test000001', seq: 4, kind: 'finish', reason: 'completed' },
    ] as StreamEvent[];
    const assembly = assembleChat(events);
    expect(assembly.text).toBe('Hi');
    expect(assembly.toolCalls).toEqual([{ id: 'call_1', name: 'search', arguments: '{"q":"x"}' }]);
    expect(assembly.finishReason).toBe('tool_calls');
    expect(assembly.usage).toEqual({ prompt_tokens: 10, completion_tokens: 5, total_tokens: 15 });

    const response = toChatCompletionResponse({
      id: 'chatcmpl_1',
      created: 1,
      model: MODEL,
      candidateId: MODEL,
      assembly,
    });
    expect(response).toMatchObject({
      id: 'chatcmpl_1',
      object: 'chat.completion',
      model: MODEL,
      heimdall_candidate: MODEL,
    });
    const choice = (response['choices'] as unknown[])[0] as Record<string, unknown>;
    expect(choice['finish_reason']).toBe('tool_calls');
    expect((choice['message'] as Record<string, unknown>)['content']).toBe('Hi');
  });

  it('fails assembly on error events and truncated mapping', () => {
    const events = [
      { attempt: 'att_test000001', seq: 0, kind: 'text', delta: 'part' },
      {
        attempt: 'att_test000001',
        seq: 1,
        kind: 'error',
        error: { code: 'PROVIDER_UNAVAILABLE', message: 'down', retryable: true },
      },
    ] as StreamEvent[];
    const assembly = assembleChat(events);
    expect(assembly.failed?.code).toBe('PROVIDER_UNAVAILABLE');

    const truncated = assembleChat(
      textEvents('x').map((e) => (e.kind === 'finish' ? { ...e, reason: 'truncated' } : e)),
    );
    expect(truncated.finishReason).toBe('length');
  });

  it('maps deltas to chat chunks with stable tool indexes', () => {
    const state = { toolIndexes: new Map<string, number>(), nextToolIndex: 0 };
    const chunks = toChatChunks(
      {
        attempt: 'att_test000001',
        seq: 1,
        kind: 'tool_call',
        callId: 'call_9',
        name: 'a',
        argumentsFragment: '{}',
      },
      state,
    );
    const delta = (chunks[0]?.['choices'] as unknown[])[0] as Record<string, unknown>;
    expect((delta['delta'] as Record<string, unknown>)['tool_calls']).toEqual([
      { index: 0, id: 'call_9', function: { name: 'a', arguments: '{}' } },
    ]);
    const second = toChatChunks(
      {
        attempt: 'att_test000001',
        seq: 2,
        kind: 'tool_call',
        callId: 'call_9',
        argumentsFragment: 'x',
      },
      state,
    );
    const delta2 = (second[0]?.['choices'] as unknown[])[0] as Record<string, unknown>;
    expect((delta2['delta'] as Record<string, unknown>)['tool_calls']).toEqual([
      { index: 0, id: 'call_9', function: { arguments: 'x' } },
    ]);
  });

  it('maps deltas to responses events and completed/failed terminals', () => {
    const state = { itemId: 'msg_1', outputIndex: 0 };
    expect(toResponsesEvents(textEvents('hi')[0] as StreamEvent, state)[0]?.['type']).toBe(
      'response.output_text.delta',
    );
    expect(
      toResponsesEvents(
        { attempt: 'a', seq: 0, kind: 'finish', reason: 'completed' } as StreamEvent,
        state,
      )[0]?.['type'],
    ).toBe('response.completed');
    expect(
      toResponsesEvents(
        {
          attempt: 'a',
          seq: 0,
          kind: 'error',
          error: { code: 'PROVIDER_UNAVAILABLE', message: 'y', retryable: false },
        } as unknown as StreamEvent,
        state,
      )[0]?.['type'],
    ).toBe('response.failed');

    const response = toResponsesResponse({
      id: 'resp_1',
      created: 1,
      model: MODEL,
      candidateId: MODEL,
      assembly: assembleChat(textEvents('hi')),
    });
    expect(response).toMatchObject({
      id: 'resp_1',
      object: 'response',
      status: 'completed',
      model: MODEL,
    });
  });

  it('maps heimdall errors to official bodies with matching status', () => {
    expect(
      toCompatError({ code: 'UNSUPPORTED_OPTION', message: 'm', retryable: false }).status,
    ).toBe(400);
    expect(toCompatError({ code: 'POLICY_DENIED', message: 'm', retryable: false }).status).toBe(
      403,
    );
    expect(
      toCompatError({ code: 'NO_ELIGIBLE_MODEL', message: 'm', retryable: false }).status,
    ).toBe(422);
    const mapped = toCompatError({ code: 'BUDGET_EXCEEDED', message: 'over', retryable: false });
    expect(mapped).toEqual({
      status: 429,
      body: { error: { message: 'over', type: 'BUDGET_EXCEEDED', code: 'BUDGET_EXCEEDED' } },
    });
  });
});

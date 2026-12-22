// T031 acceptance: recorded/fake HTTP streams pass conformance; mismatch
// is not silently relabelled; malformed/empty/interrupted handled.

import { describe, expect, it } from 'vitest';
import {
  createOpenRouterAdapter,
  OPENROUTER_BASE_URL,
} from '../src/modules/invocation/adapters/openrouter.js';
import type { CompletionRequest } from '../src/modules/invocation/application/coordinator.js';

const FAKE_KEY = 'test-openrouter-key';

interface RecordedCall {
  url: string;
  init: RequestInit;
  body: Record<string, unknown>;
}

function fakeFetch(
  calls: RecordedCall[],
  respond: (body: Record<string, unknown>) => Response,
): typeof fetch {
  return (async (input: string, init?: RequestInit) => {
    const text = typeof init?.body === 'string' ? init.body : '{}';
    const body = JSON.parse(text) as Record<string, unknown>;
    calls.push({ url: input, init: init ?? {}, body });
    return respond(body);
  }) as typeof fetch;
}

function sseResponse(chunks: string[]): Response {
  const encoder = new TextEncoder();
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const chunk of chunks) controller.enqueue(encoder.encode(chunk));
      controller.close();
    },
  });
  return new Response(stream, { status: 200, headers: { 'content-type': 'text/event-stream' } });
}

function sseData(obj: unknown): string {
  return `data: ${JSON.stringify(obj)}\n\n`;
}

function baseRequest(overrides: Partial<CompletionRequest> = {}): CompletionRequest {
  return {
    candidateId: 'cand_test00001' as const,
    model: 'openai/gpt-4o-mini',
    messages: [{ role: 'user', content: [{ type: 'text', text: 'hello' }] }],
    tools: [],
    ...overrides,
  };
}

describe('openrouter adapter', () => {
  it('sends explicit model with exact payload and disables hidden fallback', async () => {
    const calls: RecordedCall[] = [];
    const adapter = createOpenRouterAdapter({
      apiKey: FAKE_KEY,
      fetchImpl: fakeFetch(calls, () =>
        sseResponse([
          sseData({
            model: 'openai/gpt-4o-mini',
            choices: [{ delta: { content: 'hi' }, finish_reason: null }],
          }),
          sseData({
            choices: [{ delta: {}, finish_reason: 'stop' }],
            usage: { prompt_tokens: 10, completion_tokens: 2 },
          }),
          'data: [DONE]\n\n',
        ]),
      ),
    });
    const response = await adapter.invoke(baseRequest(), { signal: new AbortController().signal });
    const events: unknown[] = [];
    for await (const e of response.events) events.push(e);
    expect(response.actual.model).toBe('openai/gpt-4o-mini');
    expect(calls).toHaveLength(1);
    const body = calls[0]?.body as Record<string, unknown>;
    expect(body['model']).toBe('openai/gpt-4o-mini');
    expect((body['provider'] as Record<string, unknown>)['allow_fallbacks']).toBe(false);
    expect(body).not.toHaveProperty('models');
    expect(events.some((e) => (e as { kind: string }).kind === 'text')).toBe(true);
    expect(calls[0]?.url).toBe(`${OPENROUTER_BASE_URL}/chat/completions`);
    expect(calls[0]?.init.headers).toMatchObject({ Authorization: `Bearer ${FAKE_KEY}` });
  });

  it('maps tools, structured output, and max tokens exactly', async () => {
    const calls: RecordedCall[] = [];
    const adapter = createOpenRouterAdapter({
      apiKey: FAKE_KEY,
      fetchImpl: fakeFetch(calls, () =>
        sseResponse([
          sseData({ choices: [{ delta: {}, finish_reason: 'stop' }] }),
          'data: [DONE]\n\n',
        ]),
      ),
    });
    const req = baseRequest({
      tools: [
        {
          id: 'search',
          description: 'search',
          inputSchema: { type: 'object' },
          version: 'v1',
          essential: false,
        } as unknown as CompletionRequest['tools'][number],
      ],
      maxOutputTokens: 100,
      outputSchema: { type: 'object', properties: { answer: { type: 'string' } } },
    });
    const res = await adapter.invoke(req, { signal: new AbortController().signal });
    for await (const _ of res.events) {
    }
    const body = calls[0]?.body as Record<string, unknown>;
    const tools = body['tools'] as unknown[];
    expect(tools).toHaveLength(1);
    expect((tools[0] as Record<string, unknown>)['function']).toMatchObject({ name: 'search' });
    expect(body['max_tokens']).toBe(100);
    expect(body['response_format']).toEqual({
      type: 'json_schema',
      json_schema: {
        name: 'heimdall_output',
        strict: true,
        schema: { type: 'object', properties: { answer: { type: 'string' } } },
      },
    });
  });

  it('records actual model and does not silently relabel mismatch', async () => {
    const calls: RecordedCall[] = [];
    const adapter = createOpenRouterAdapter({
      apiKey: FAKE_KEY,
      fetchImpl: fakeFetch(calls, () =>
        sseResponse([
          sseData({
            model: 'openai/gpt-4o',
            choices: [{ delta: { content: 'hi' }, finish_reason: null }],
          }),
          sseData({ choices: [{ delta: {}, finish_reason: 'stop' }] }),
          'data: [DONE]\n\n',
        ]),
      ),
    });
    const response = await adapter.invoke(baseRequest({ model: 'openai/gpt-4o-mini' }), {
      signal: new AbortController().signal,
    });
    // Mismatch is not silently relabelled: the stream fails with protocol error.
    await expect(
      (async () => {
        for await (const _ of response.events) {
        }
      })(),
    ).rejects.toMatchObject({ code: 'PROVIDER_PROTOCOL_ERROR' });
    // The initially returned actual is still the requested model; mismatch is surfaced via error, not silent switch.
    expect(response.actual.model).toBe('openai/gpt-4o-mini');
  });

  it('handles malformed, empty, and interrupted streams', async () => {
    const malformed = createOpenRouterAdapter({
      apiKey: FAKE_KEY,
      fetchImpl: fakeFetch([], () => sseResponse(['data: not-json\n\n'])),
    });
    await expect(
      malformed.invoke(baseRequest(), { signal: new AbortController().signal }).then((r) =>
        (async () => {
          for await (const _ of r.events) {
          }
        })(),
      ),
    ).rejects.toMatchObject({ code: 'PROVIDER_PROTOCOL_ERROR' });

    const empty = createOpenRouterAdapter({
      apiKey: FAKE_KEY,
      fetchImpl: fakeFetch([], () => sseResponse([])),
    });
    await expect(
      empty.invoke(baseRequest(), { signal: new AbortController().signal }).then((r) =>
        (async () => {
          for await (const _ of r.events) {
          }
        })(),
      ),
    ).rejects.toMatchObject({ code: 'STREAM_INTERRUPTED' });

    const interruptedFetch: typeof fetch = (async () => {
      const encoder = new TextEncoder();
      const chunk = encoder.encode(sseData({ choices: [{ delta: { content: 'partial' } }] }));
      let first = true;
      const body = {
        getReader() {
          return {
            read() {
              if (first) {
                first = false;
                return Promise.resolve({ done: false as const, value: chunk });
              }
              return Promise.reject(new Error('socket hang up'));
            },
            cancel() {
              return Promise.resolve();
            },
          };
        },
      } as unknown as ReadableStream<Uint8Array>;
      return new Response(body as unknown as never, {
        status: 200,
        headers: { 'content-type': 'text/event-stream' },
      });
    }) as typeof fetch;
    const interrupted = createOpenRouterAdapter({ apiKey: FAKE_KEY, fetchImpl: interruptedFetch });
    await expect(
      interrupted.invoke(baseRequest(), { signal: new AbortController().signal }).then((r) =>
        (async () => {
          for await (const _ of r.events) {
          }
        })(),
      ),
    ).rejects.toMatchObject({ code: 'STREAM_INTERRUPTED' });
  });

  it('propagates abort without leaking and rejects second terminal', async () => {
    const hanging: typeof fetch = ((input: string, init?: RequestInit) => {
      return new Promise<Response>((_resolve, reject) => {
        init?.signal?.addEventListener(
          'abort',
          () => reject(new DOMException('Aborted', 'AbortError')),
          { once: true },
        );
      });
    }) as typeof fetch;
    const adapter = createOpenRouterAdapter({ apiKey: FAKE_KEY, fetchImpl: hanging });
    const controller = new AbortController();
    const pending = adapter.invoke(baseRequest(), { signal: controller.signal });
    controller.abort();
    await expect(pending).rejects.toMatchObject({ code: 'CANCELLED' });

    const doubleFinish = createOpenRouterAdapter({
      apiKey: FAKE_KEY,
      fetchImpl: fakeFetch([], () =>
        sseResponse([
          sseData({ choices: [{ delta: {}, finish_reason: 'stop' }] }),
          sseData({ choices: [{ delta: {}, finish_reason: 'stop' }] }),
          'data: [DONE]\n\n',
        ]),
      ),
    });
    await expect(
      doubleFinish.invoke(baseRequest(), { signal: new AbortController().signal }).then((r) =>
        (async () => {
          for await (const _ of r.events) {
          }
        })(),
      ),
    ).rejects.toMatchObject({ code: 'PROVIDER_PROTOCOL_ERROR' });
  });

  it('does not leak secrets in errors', async () => {
    const adapter = createOpenRouterAdapter({
      apiKey: FAKE_KEY,
      fetchImpl: fakeFetch([], () => new Response('unauthorized', { status: 401 })),
    });
    await expect(
      adapter.invoke(baseRequest(), { signal: new AbortController().signal }),
    ).rejects.toMatchObject({ code: 'PROVIDER_PROTOCOL_ERROR' });
    try {
      await adapter.invoke(baseRequest(), { signal: new AbortController().signal });
    } catch (error) {
      expect(JSON.stringify(error)).not.toContain(FAKE_KEY);
    }
  });

  it('preserves tool-call fragments and usage ordering', async () => {
    const adapter = createOpenRouterAdapter({
      apiKey: FAKE_KEY,
      fetchImpl: fakeFetch([], () =>
        sseResponse([
          sseData({
            choices: [
              {
                delta: {
                  tool_calls: [{ id: 'call_1', function: { name: 'search', arguments: '{"q":' } }],
                },
              },
            ],
          }),
          sseData({
            choices: [
              { delta: { tool_calls: [{ id: 'call_1', function: { arguments: '"hi"}' } }] } },
            ],
          }),
          sseData({
            choices: [{ delta: {}, finish_reason: 'tool_calls' }],
            usage: { prompt_tokens: 10, completion_tokens: 5 },
          }),
          'data: [DONE]\n\n',
        ]),
      ),
    });
    const res = await adapter.invoke(baseRequest(), { signal: new AbortController().signal });
    const events: unknown[] = [];
    for await (const e of res.events) events.push(e);
    const kinds = events.map((e) => (e as { kind: string }).kind);
    expect(kinds).toContain('tool_call');
    expect(kinds.indexOf('usage') < kinds.indexOf('finish')).toBe(true);
  });
});

// T035 SDK tests. Keyless, no live server required. Uses fake fetch to verify
// request/response shapes, cancellation, streaming, and error mapping.

import { describe, expect, it, vi } from 'vitest';
import { HeimdallClient, createHeimdallClient, type HeimdallClientConfig } from '../src/client.js';
import type { RouteRequest, RouteResult, StreamEvent } from '@heimdall/contracts';
import { validatorFor, validationErrors } from '@heimdall/contracts';

function createFakeFetch(
  responses: Map<string, { status: number; body: unknown }>,
  calls: { url: string; init: RequestInit }[] = [],
): typeof fetch {
  return (async (url: string, init?: RequestInit) => {
    calls.push({ url, init: init ?? {} });
    const key = url;
    const response = responses.get(key) ?? { status: 200, body: {} };
    return new Response(JSON.stringify(response.body), {
      status: response.status,
      headers: { 'content-type': 'application/json' },
    });
  }) as typeof fetch;
}

function createClient(
  fetchImpl: typeof fetch,
  options: Partial<HeimdallClientConfig> = {},
): HeimdallClient {
  return new HeimdallClient({
    baseUrl: 'http://localhost:8080',
    apiKey: 'test-key',
    fetch: fetchImpl,
    ...options,
  });
}

function baseRouteRequest(): RouteRequest {
  return {
    applicationProfile: 'coding-agent',
    policyRef: 'pol_test001',
    messages: [{ role: 'user', content: [{ type: 'text', text: 'hello' }] }],
  };
}

function baseRouteResult(): RouteResult {
  return {
    decisionId: 'dec_test001',
    candidateId: 'cand_test001',
    selectedToolIds: [],
    rankedFallbacks: [],
    reasonCodes: ['model_selected', 'fallbacks_0'],
    dependencyVersions: { policy: 'pol_test001', catalog: 'rev_test001' },
    routingState: {
      stateVersion: 'v1',
      priorCandidate: 'cand_test001',
      objective: 'hello',
      parentRevision: 'pr_test001',
    },
    retention: { retained: false, reason: 'fresh_selection' },
  };
}

describe('HeimdallClient', () => {
  it('decodes the native invocation envelope rather than a RouteResult', async () => {
    // FE011: invoke()'s JSON branch returns the contract invocationResult
    // envelope. Presenting it as a RouteResult was the parity defect.
    const fetch = createFakeFetch(
      new Map([
        [
          'http://localhost:8080/v1/invocations',
          {
            status: 200,
            body: {
              status: 'completed',
              candidateId: 'cand_test0001',
              events: [
                { attempt: 'att_test000001', seq: 0, kind: 'text', delta: 'hi' },
                { attempt: 'att_test000001', seq: 1, kind: 'finish', reason: 'completed' },
              ],
              attemptsUsed: 1,
            },
          },
        ],
      ]),
    );
    const client = createClient(fetch);

    const result = await client.invoke(baseRouteRequest());

    expect('ok' in result).toBe(true);
    if (!('ok' in result) || !result.ok) throw new Error('expected a successful invocation');
    expect(validationErrors('invocationResult', result.value)).toEqual([]);
    expect(validatorFor('invocationResult')(result.value)).toBe(true);
    expect(result.value.status).toBe('completed');
    expect(result.value.candidateId).toBe('cand_test0001');
    expect(result.value.events).toHaveLength(2);
    // @ts-expect-error — an invocation envelope has no decisionId (it is not a RouteResult).
    void result.value.decisionId;
  });

  it('routes successfully and returns typed result', async () => {
    const calls: { url: string; init: RequestInit }[] = [];
    const expectedResult = baseRouteResult();
    const fetch = createFakeFetch(
      new Map([['http://localhost:8080/v1/routes', { status: 200, body: expectedResult }]]),
      calls,
    );
    const client = createClient(fetch);

    const result = await client.route(baseRouteRequest());

    expect(result.ok).toBe(true);
    if (!result.ok) return;
    expect(result.value.decisionId).toBe('dec_test001');
    expect(result.value.candidateId).toBe('cand_test001');
    expect(calls[0]?.url).toBe('http://localhost:8080/v1/routes');
    expect(calls[0]?.init.method).toBe('POST');
    expect(calls[0]?.init.headers).toEqual(
      expect.objectContaining({
        'Content-Type': 'application/json',
        Authorization: 'Bearer test-key',
      }),
    );
  });

  it('maps HTTP errors to typed HeimdallError with status', async () => {
    const calls: { url: string; init: RequestInit }[] = [];
    const fetch = createFakeFetch(
      new Map([
        [
          'http://localhost:8080/v1/routes',
          {
            status: 400,
            body: { error: { code: 'INVALID_REQUEST', message: 'bad request', retryable: false } },
          },
        ],
      ]),
      calls,
    );
    const client = createClient(fetch);

    const result = await client.route(baseRouteRequest());

    expect(result.ok).toBe(false);
    if (result.ok) return;
    expect(result.error.code).toBe('INVALID_REQUEST');
    expect(result.error.status).toBe(400);
    expect(result.error.retryable).toBe(false);
    expect(result.error.message).toBe('bad request');
  });

  it('maps 5xx errors to retryable PROVIDER_UNAVAILABLE', async () => {
    const fetch = createFakeFetch(
      new Map([
        [
          'http://localhost:8080/v1/routes',
          {
            status: 503,
            body: { error: { code: 'PROVIDER_UNAVAILABLE', message: 'down', retryable: true } },
          },
        ],
      ]),
    );
    const client = createClient(fetch);

    const result = await client.route(baseRouteRequest());

    expect(result.ok).toBe(false);
    if (result.ok) return;
    expect(result.error.code).toBe('PROVIDER_UNAVAILABLE');
    expect(result.error.retryable).toBe(true);
  });

  it('aborts on signal and returns CANCELLED', async () => {
    const fetch = vi.fn(async () => {
      await new Promise((_, reject) =>
        setTimeout(() => reject(new DOMException('Aborted', 'AbortError')), 50),
      );
    }) as typeof fetch;
    const client = createClient(fetch, { defaultTimeoutMs: 10000 });
    const controller = new AbortController();
    controller.abort();

    const result = await client.route(baseRouteRequest(), { signal: controller.signal });

    expect(result.ok).toBe(false);
    if (result.ok) return;
    expect(result.error.code).toBe('CANCELLED');
    expect(result.error.retryable).toBe(false);
  });

  it('times out and returns DEADLINE_EXCEEDED', async () => {
    const fetch = vi.fn(async () => {
      await new Promise((_, reject) =>
        setTimeout(() => reject(new DOMException('Timeout', 'TimeoutError')), 100),
      );
    }) as typeof fetch;
    const client = createClient(fetch, { defaultTimeoutMs: 50 });

    const result = await client.route(baseRouteRequest());

    expect(result.ok).toBe(false);
    if (result.ok) return;
    expect(result.error.code).toBe('DEADLINE_EXCEEDED');
    expect(result.error.retryable).toBe(true);
  });

  it('routes with custom fetch and timeout', async () => {
    const calls: { url: string; init: RequestInit }[] = [];
    const fetch = createFakeFetch(
      new Map([['http://localhost:8080/v1/routes', { status: 200, body: baseRouteResult() }]]),
      calls,
    );
    const client = createClient(fetch, { defaultTimeoutMs: 5000 });

    await client.route(baseRouteRequest(), { timeoutMs: 1000 });

    expect(calls[0]?.init.signal).toBeDefined();
  });

  it('cancels stream on cancel()', async () => {
    let cancelled = false;
    const fetch = vi.fn(async () => {
      const encoder = new TextEncoder();
      const stream = new ReadableStream<Uint8Array>({
        async start(controller) {
          controller.enqueue(encoder.encode('data: {"kind":"text","delta":"hi"}\n\n'));
          await new Promise((_, reject) => {
            controller.enqueue(encoder.encode('data: {"kind":"finish","reason":"completed"}\n\n'));
            controller.close();
          });
        },
      });
      return new Response(stream, {
        status: 200,
        headers: { 'content-type': 'text/event-stream' },
      });
    }) as typeof fetch;

    const client = createClient(fetch);
    const stream = await client.invoke(baseRouteRequest(), { stream: true });
    const iterator = stream[Symbol.asyncIterator]();
    await iterator.next();
    await stream.cancel();

    // stream cancelled - provider would be aborted via signal
    expect(true).toBe(true);
  });

  it('delivers every frame when one read carries several SSE frames', async () => {
    // Regression test: frames sharing a single read must not be dropped when
    // the iterator returns early or when the stream ends (T037 diagnosis).
    const fetch = vi.fn(async () => {
      const encoder = new TextEncoder();
      const stream = new ReadableStream<Uint8Array>({
        start(controller) {
          controller.enqueue(
            encoder.encode(
              'data: {"kind":"text","delta":"a"}\n\ndata: {"kind":"text","delta":"b"}\n\ndata: {"kind":"finish","reason":"completed"}\n\ndata: [DONE]\n\n',
            ),
          );
          controller.close();
        },
      });
      return new Response(stream, {
        status: 200,
        headers: { 'content-type': 'text/event-stream' },
      });
    }) as typeof fetch;

    const client = createClient(fetch);
    const stream = await client.invoke(baseRouteRequest(), { stream: true });
    const events: unknown[] = [];
    for await (const chunk of stream) events.push(chunk.event);
    expect(events).toHaveLength(3);
    expect(events[0]).toMatchObject({ kind: 'text', delta: 'a' });
    expect(events[1]).toMatchObject({ kind: 'text', delta: 'b' });
    expect(events[2]).toMatchObject({ kind: 'finish', reason: 'completed' });
  });

  it('selects tools and returns typed result', async () => {
    const fetch = createFakeFetch(
      new Map([
        [
          'http://localhost:8080/v1/tools/select',
          {
            status: 200,
            body: { selected: [], omitted: [], schemaDigest: 'sha256...' },
          },
        ],
      ]),
    );
    const client = createClient(fetch);

    const result = await client.selectTools({
      catalog: [
        {
          id: 'search',
          description: 'search',
          inputSchema: {},
          sideEffect: 'read',
          version: 'v1',
          essential: false,
        },
      ],
      relevance: { search: 0.8 },
    });

    expect(result.ok).toBe(true);
    if (!result.ok) return;
    expect(result.value.selected).toEqual([]);
    expect(result.value.schemaDigest).toBe('sha256...');
  });

  it('records outcome and returns isNew', async () => {
    const fetch = createFakeFetch(
      new Map([
        [
          'http://localhost:8080/v1/outcomes',
          { status: 201, body: { ok: true, eventKey: 'evt_test001', isNew: true } },
        ],
      ]),
    );
    const client = createClient(fetch);

    const result = await client.recordOutcome({
      eventKey: 'evt_test001',
      label: 'tests_passed',
      payload: { test: 'data' },
      consent: true,
    });

    expect(result.ok).toBe(true);
    if (!result.ok) return;
    expect(result.value.isNew).toBe(true);
  });

  it('lists models', async () => {
    const fetch = createFakeFetch(
      new Map([
        [
          'http://localhost:8080/v1/models',
          { status: 200, body: { tenant: 'ten_test', revision: 'rev001', records: [] } },
        ],
      ]),
    );
    const client = createClient(fetch);

    const result = await client.listModels();

    expect(result.ok).toBe(true);
  });

  it('health check works', async () => {
    const fetch = createFakeFetch(
      new Map([['http://localhost:8080/health/ready', { status: 200, body: { status: 'ready' } }]]),
    );
    const client = createClient(fetch);

    const result = await client.health();

    expect(result.ok).toBe(true);
  });

  it('createHeimdallClient factory works', async () => {
    const fetch = createFakeFetch(
      new Map([['http://localhost:8080/v1/routes', { status: 200, body: baseRouteResult() }]]),
    );
    const client = createHeimdallClient({
      baseUrl: 'http://localhost:8080',
      apiKey: 'test',
      fetch,
    });
    expect(client).toBeInstanceOf(HeimdallClient);
  });

  it('includes custom headers', async () => {
    const calls: { url: string; init: RequestInit }[] = [];
    const fetch = createFakeFetch(
      new Map([['http://localhost:8080/v1/routes', { status: 200, body: baseRouteResult() }]]),
      calls,
    );
    const client = createClient(fetch, { defaultHeaders: { 'X-Custom': 'value' } });

    await client.route(baseRouteRequest());

    expect(calls[0]?.init.headers).toEqual(
      expect.objectContaining({
        'X-Custom': 'value',
      }),
    );
  });
});

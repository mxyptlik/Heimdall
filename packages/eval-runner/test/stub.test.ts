// Stub-gateway tests (T041). Script lookup is exact; anything unscripted
// fails loudly instead of inventing a response.
import { describe, expect, it } from 'vitest';
import type { CandidateId, RouteRequest } from '@heimdall/contracts';
import { createStubGateway } from '../src/stub.js';
import type { ReplayScripts } from '../src/types.js';

const SCRIPTS: ReplayScripts = {
  catalog: [
    {
      candidateId: 'cand_eval00000001',
      revision: 'rev_eval000001',
      providerFamily: 'stub-a',
      model: 'stub-strong',
      prices: {
        effectiveAt: '2026-09-24T00:00:00Z',
        input: { currency: 'USD', perMillionUnits: '1.00' },
        output: { currency: 'USD', perMillionUnits: '2.00' },
      },
    },
  ],
  attempts: {
    'task-1::cfg::attempt1': {
      route: { decisionId: 'dec_eval00000001', candidateId: 'cand_eval00000001' },
      events: [
        { attempt: 'att_eval00000001', seq: 0, kind: 'text', delta: 'hi' },
        {
          attempt: 'att_eval00000001',
          seq: 1,
          kind: 'usage',
          usage: { inputTokens: 10, outputTokens: 5 },
        },
        { attempt: 'att_eval00000001', seq: 2, kind: 'finish', reason: 'completed' },
      ],
      latencyMs: 42,
    },
  },
};

function routeRequest(prompt: string, candidate: string): RouteRequest {
  return {
    applicationProfile: 'chat',
    policyRef: 'pol_eval000001',
    messages: [{ role: 'user', content: [{ type: 'text', text: prompt }] }],
    toolSelection: { enabled: false },
    modelPin: { candidate: candidate as CandidateId, allowFallback: false },
  };
}

async function post(
  fetch: typeof globalThis.fetch,
  url: string,
  body: unknown,
): Promise<{ status: number; json: unknown; text: string }> {
  const response = await fetch(url, { method: 'POST', body: JSON.stringify(body) });
  const text = await response.text();
  let json: unknown = null;
  try {
    json = JSON.parse(text);
  } catch {
    // SSE bodies are not JSON.
  }
  return { status: response.status, json, text };
}

describe('createStubGateway', () => {
  it('serves catalog, routes, and sequenced invocations', async () => {
    const gateway = createStubGateway(SCRIPTS);
    gateway.registerTask('do it', 'task-1');
    gateway.registerConfig('cand_eval00000001', 'cfg');
    const models = await gateway.fetch('http://x/v1/models');
    expect(models.status).toBe(200);
    const catalog = (await models.json()) as {
      revision: string;
      records: { candidateId: string }[];
    };
    expect(catalog.revision).toBe('rev_eval000001');
    expect(catalog.records.map((record) => record.candidateId)).toEqual(['cand_eval00000001']);

    const route = await post(
      gateway.fetch,
      'http://x/v1/routes',
      routeRequest('do it', 'cand_eval00000001'),
    );
    expect(route.status).toBe(200);
    expect(route.json).toMatchObject({
      decisionId: 'dec_eval00000001',
      candidateId: 'cand_eval00000001',
    });

    const invoke = await post(gateway.fetch, 'http://x/v1/invocations', {
      routeRequest: routeRequest('do it', 'cand_eval00000001'),
    });
    expect(invoke.status).toBe(200);
    expect(invoke.text).toContain('data: [DONE]');
    expect(invoke.text).toContain('"delta":"hi"');
  });

  it('fails loudly on unknown tasks, pins, and attempts', async () => {
    const gateway = createStubGateway(SCRIPTS);
    gateway.registerTask('do it', 'task-1');
    gateway.registerConfig('cand_eval00000001', 'cfg');
    const unknownTask = await post(
      gateway.fetch,
      'http://x/v1/routes',
      routeRequest('other', 'cand_eval00000001'),
    );
    expect(unknownTask.status).toBe(400);
    expect(unknownTask.json).toMatchObject({ error: { code: 'INVALID_REQUEST' } });
    const unknownPin = await post(gateway.fetch, 'http://x/v1/invocations', {
      routeRequest: routeRequest('do it', 'cand_eval00000009'),
    });
    expect(unknownPin.status).toBe(400);
    // First invocation consumes attempt1; the second has no script.
    await post(gateway.fetch, 'http://x/v1/invocations', {
      routeRequest: routeRequest('do it', 'cand_eval00000001'),
    });
    const missing = await post(gateway.fetch, 'http://x/v1/invocations', {
      routeRequest: routeRequest('do it', 'cand_eval00000001'),
    });
    expect(missing.status).toBe(400);
    expect(missing.json).toMatchObject({ error: { code: 'INVALID_REQUEST' } });
  });
});

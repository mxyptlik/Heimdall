// T048 parity tests: the TypeScript SDK consumes the same language-neutral
// fixtures as the Python SDK, so error mapping and stream-event semantics are
// asserted from both sides instead of assumed to agree.
import { readFileSync, readdirSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';
import { HeimdallClient } from '../src/client.js';
import type { RouteRequest } from '@heimdall/contracts';

const HERE = dirname(fileURLToPath(import.meta.url));
const PARITY_DIR = join(HERE, '..', '..', 'parity');
const FIXTURE_DIR = join(
  HERE,
  '..',
  '..',
  '..',
  'packages',
  'contracts',
  'test',
  'fixtures',
  'invocation',
);

interface ParityCase {
  name: string;
  status: number;
  body: unknown;
  expected: { code: string; message: string; retryable: boolean; status: number };
}

interface ParityFile {
  defaults: { certainty: string };
  cases: ParityCase[];
}

interface StreamFixture {
  name: string;
  valid: boolean;
  events: unknown[];
}

const PARITY = JSON.parse(
  readFileSync(join(PARITY_DIR, 'error-mapping.v1.json'), 'utf8'),
) as ParityFile;

function loadStreamFixtures(): StreamFixture[] {
  return readdirSync(FIXTURE_DIR)
    .filter((name) => name.endsWith('.json'))
    .map((name) => JSON.parse(readFileSync(join(FIXTURE_DIR, name), 'utf8')) as StreamFixture);
}

function request(): RouteRequest {
  return {
    applicationProfile: 'coding-agent',
    policyRef: 'pol_test001',
    messages: [{ role: 'user', content: [{ type: 'text', text: 'hello' }] }],
  };
}

function jsonFetch(status: number, body: unknown): typeof fetch {
  return (async () =>
    new Response(JSON.stringify(body), {
      status,
      headers: { 'content-type': 'application/json' },
    })) as typeof fetch;
}

function sseFetch(text: string): typeof fetch {
  return (async () =>
    new Response(text, {
      status: 200,
      headers: { 'content-type': 'text/event-stream' },
    })) as typeof fetch;
}

function sseText(events: unknown[], malformedBefore?: number): string {
  const parts: string[] = [];
  events.forEach((event, index) => {
    if (malformedBefore === index) parts.push('data: {not json\n\n');
    parts.push(`data: ${JSON.stringify(event)}\n\n`);
  });
  parts.push('data: [DONE]\n\n');
  return parts.join('');
}

describe('SDK parity: error mapping', () => {
  for (const testCase of PARITY.cases) {
    it(`maps ${testCase.name} exactly as the Python SDK does`, async () => {
      const client = new HeimdallClient({
        baseUrl: 'http://localhost:8080',
        apiKey: 'test-key',
        fetch: jsonFetch(testCase.status, testCase.body),
      });
      const result = await client.route(request());
      expect(result.ok).toBe(false);
      if (result.ok) return;
      expect(result.error.code).toBe(testCase.expected.code);
      expect(result.error.message).toBe(testCase.expected.message);
      expect(result.error.retryable).toBe(testCase.expected.retryable);
      expect(result.error.status).toBe(testCase.expected.status);
      expect(result.error.certainty).toBe(PARITY.defaults.certainty);
    });
  }
});

describe('SDK parity: stream events', () => {
  const fixtures = loadStreamFixtures().filter((fixture) => fixture.valid);
  it('loads the contract fixtures', () => {
    expect(fixtures.map((fixture) => fixture.name)).toContain('interleaved-tool-calls');
  });
  for (const fixture of fixtures) {
    it(`parses ${fixture.name} into the fixture event sequence`, async () => {
      const client = new HeimdallClient({
        baseUrl: 'http://localhost:8080',
        apiKey: 'test-key',
        fetch: sseFetch(sseText(fixture.events)),
      });
      const stream = await client.invoke(request(), { stream: true });
      if (!('cancel' in stream)) throw new Error('expected a stream');
      const events: unknown[] = [];
      for await (const chunk of stream) events.push(chunk.event);
      expect(events).toEqual(fixture.events);
    });
  }

  it('skips malformed frames exactly as the Python SDK does', async () => {
    const events = [
      { attempt: 'att_1', seq: 0, kind: 'text', delta: 'a' },
      { attempt: 'att_1', seq: 1, kind: 'finish', reason: 'completed' },
    ];
    const client = new HeimdallClient({
      baseUrl: 'http://localhost:8080',
      apiKey: 'test-key',
      fetch: sseFetch(sseText(events, 1)),
    });
    const stream = await client.invoke(request(), { stream: true });
    if (!('cancel' in stream)) throw new Error('expected a stream');
    const parsed: unknown[] = [];
    for await (const chunk of stream) parsed.push(chunk.event);
    expect(parsed).toEqual(events);
  });
});

// Stub Heimdall gateway for keyless end-to-end boots (T040a probe, T040b suite).
// Plain node, no dependencies. Serves canned route/model/invocation responses
// with per-call counters so multi-turn scripts stay deterministic. Every
// request is appended to a JSONL request log for black-box assertions.
//
// Env:
//   STUB_PORT            port to listen on (default 8377)
//   STUB_CANDIDATE       primary candidate id (default cand_live00000001)
//   STUB_SELECTED_TOOLS  comma-separated selected tool ids (default read)
//   STUB_REQUEST_LOG     path of the JSONL request log (default ./stub-requests.jsonl)
//   STUB_SCENARIO        read-file (default) | no-eligible
//   STUB_EXIT_AFTER      exit(0) this many ms after the last invocation (default 0 = stay up)
//   STUB_MAX_INVOCATIONS exit(0) after serving this many invocations (default 0 = unlimited)
//
// Scenarios:
//   read-file   routes name the primary selecting ['read']; the first
//               invocation streams a `read` tool call for notes.txt, later
//               invocations stream a final text answer.
//   no-eligible every route fails NO_ELIGIBLE_MODEL (HTTP 500 envelope).

import { createServer } from 'node:http';
import { appendFileSync } from 'node:fs';

const PORT = Number(process.env.STUB_PORT ?? 8377);
const CANDIDATE = process.env.STUB_CANDIDATE ?? 'cand_live00000001';
const SELECTED_TOOLS = (process.env.STUB_SELECTED_TOOLS ?? 'read')
  .split(',')
  .map((name) => name.trim())
  .filter((name) => name.length > 0);
const REQUEST_LOG = process.env.STUB_REQUEST_LOG ?? './stub-requests.jsonl';
const SCENARIO = process.env.STUB_SCENARIO ?? 'read-file';
const EXIT_AFTER_MS = Number(process.env.STUB_EXIT_AFTER ?? 0);
const MAX_INVOCATIONS = Number(process.env.STUB_MAX_INVOCATIONS ?? 0);

let routes = 0;
let invocations = 0;
let exitTimer = undefined;

function log(entry) {
  appendFileSync(REQUEST_LOG, `${JSON.stringify(entry)}\n`);
}

function readJson(req) {
  return new Promise((resolve) => {
    let raw = '';
    req.on('data', (chunk) => {
      raw += chunk;
    });
    req.on('end', () => {
      try {
        resolve(raw.length === 0 ? undefined : JSON.parse(raw));
      } catch {
        resolve(undefined);
      }
    });
  });
}

function routeFixture() {
  routes += 1;
  return {
    decisionId: `dec_live${String(routes).padStart(8, '0')}`,
    candidateId: CANDIDATE,
    candidateRevision: 'rev_live00000001',
    selectedToolIds: SELECTED_TOOLS,
    rankedFallbacks: [],
    reasonCodes: ['model_selected'],
    dependencyVersions: { policy: 'pol_live000001', catalog: 'rev_live000001' },
    routingState: {
      stateVersion: 'v1',
      priorCandidate: CANDIDATE,
      objective: 'read the fixture notes',
      parentRevision: `pr_live${String(routes).padStart(8, '0')}`,
    },
    retention: { retained: false, reason: 'fresh_selection' },
  };
}

function modelsFixture() {
  return {
    tenant: 'ten_live00000001',
    revision: 'rev_live000001',
    records: [
      {
        candidateId: CANDIDATE,
        revision: 'rev_live00000001',
        providerFamily: 'stub-family',
        model: { model: 'stub-model', unresolvedAlias: false, resolvedRevision: 'stub-rev' },
        modalities: {
          text: 'verified',
          image: 'unknown',
          audio: 'unknown',
          video: 'unknown',
          file: 'unknown',
          mixed: 'unknown',
        },
        tools: { genericToolCalling: 'verified', structuredOutput: 'verified' },
        capacity: { safeInputTokens: 100000, safeOutputTokens: 8000, outputReserveTokens: 2000 },
        endpoints: { regions: ['stub-region'], providers: ['stub-family'], allowsLocal: false },
        prices: {
          effectiveAt: '2026-09-23T00:00:00Z',
          input: { currency: 'USD', perMillionUnits: '1.00' },
          output: { currency: 'USD', perMillionUnits: '2.00' },
        },
        evidence: [{ kind: 'declared', source: 'stub', observedAt: '2026-09-23T00:00:00Z' }],
        fixture: false,
      },
    ],
  };
}

function sse(events) {
  return `${events.map((event) => `data: ${JSON.stringify(event)}\n\n`).join('')}data: [DONE]\n\n`;
}

function readFileScript() {
  const attempt = `att_live${String(invocations).padStart(8, '0')}`;
  return sse([
    { attempt, seq: 0, kind: 'reasoning', delta: 'I will read the notes first.' },
    {
      attempt,
      seq: 1,
      kind: 'tool_call',
      callId: 'call_live0001',
      name: 'read',
      argumentsFragment: JSON.stringify({ file_path: 'notes.txt' }),
    },
    { attempt, seq: 2, kind: 'usage', usage: { inputTokens: 120, outputTokens: 18 } },
    { attempt, seq: 3, kind: 'finish', reason: 'completed' },
  ]);
}

function finalAnswerScript() {
  const attempt = `att_live${String(invocations).padStart(8, '0')}`;
  const text = 'The notes say: the vault code is 7-7-0-9.';
  return sse([
    { attempt, seq: 0, kind: 'text', delta: text },
    { attempt, seq: 1, kind: 'usage', usage: { inputTokens: 200, outputTokens: 12 } },
    { attempt, seq: 2, kind: 'finish', reason: 'completed' },
  ]);
}

function maybeExit() {
  if (MAX_INVOCATIONS > 0 && invocations >= MAX_INVOCATIONS) {
    setTimeout(() => process.exit(0), 500).unref();
  } else if (EXIT_AFTER_MS > 0) {
    clearTimeout(exitTimer);
    exitTimer = setTimeout(() => process.exit(0), EXIT_AFTER_MS);
  }
}

const server = createServer(async (req, res) => {
  const url = new URL(req.url ?? '/', 'http://stub');
  const body = req.method === 'POST' ? await readJson(req) : undefined;
  if (url.pathname === '/v1/routes' && req.method === 'POST') {
    if (SCENARIO === 'no-eligible') {
      log({ path: '/v1/routes', scenario: SCENARIO, body });
      res.writeHead(500, { 'content-type': 'application/json' });
      res.end(JSON.stringify({ error: { code: 'NO_ELIGIBLE_MODEL', message: 'stub: nothing eligible' } }));
      return;
    }
    const route = routeFixture();
    const messages = Array.isArray(body?.messages) ? body.messages : [];
    const userTexts = messages
      .filter((message) => message?.role === 'user')
      .flatMap((message) =>
        Array.isArray(message?.content)
          ? message.content.filter((block) => block?.type === 'text').map((block) => block.text)
          : [],
      );
    log({ path: '/v1/routes', scenario: SCENARIO, modelPin: body?.modelPin, routingState: body?.routingState, userTexts });
    res.writeHead(200, { 'content-type': 'application/json' });
    res.end(JSON.stringify(route));
    return;
  }
  if (url.pathname === '/v1/models' && req.method === 'GET') {
    log({ path: '/v1/models', scenario: SCENARIO });
    res.writeHead(200, { 'content-type': 'application/json' });
    res.end(JSON.stringify(modelsFixture()));
    return;
  }
  if (url.pathname === '/v1/invocations' && req.method === 'POST') {
    invocations += 1;
    const routeRequest = body?.routeRequest;
    const messages = Array.isArray(routeRequest?.messages) ? routeRequest.messages : [];
    // The loop derives tool results as role-tool text messages (projected),
    // not as tool-result blocks: either shape counts as prior tool output.
    const hasToolResult = messages.some(
      (message) =>
        message?.role === 'tool' ||
        (Array.isArray(message?.content) && message.content.some((block) => block?.type === 'tool-result')),
    );
    log({
      path: '/v1/invocations',
      scenario: SCENARIO,
      invocation: invocations,
      hasToolResult,
      messageRoles: messages.map((message) => message?.role),
    });
    res.writeHead(200, { 'content-type': 'text/event-stream', 'cache-control': 'no-cache' });
    res.end(hasToolResult || invocations > 1 ? finalAnswerScript() : readFileScript());
    maybeExit();
    return;
  }
  log({ path: url.pathname, method: req.method, scenario: SCENARIO, unknown: true });
  res.writeHead(404, { 'content-type': 'application/json' });
  res.end(JSON.stringify({ error: { code: 'INVALID_REQUEST', message: 'stub: unknown path' } }));
});

server.listen(PORT, '127.0.0.1', () => {
  console.log(`stub-gateway listening on 127.0.0.1:${PORT} scenario=${SCENARIO}`);
});

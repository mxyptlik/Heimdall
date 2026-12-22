// Deterministic stub gateway for replay mode (T041). A fetch-level fake
// serving the SDK's three endpoints from replay scripts: routes resolve the
// task by its prompt text and the config by its model pin, models serve the
// script catalog, and invocations replay scripted SSE per attempt counter.
// Unknown tasks, configs, or attempts fail loudly with INVALID_REQUEST;
// nothing is ever invented.
import type { CandidateProfile, RouteRequest, StreamEvent } from '@heimdall/contracts';
import type { ReplayCatalogRecord, ReplayScripts } from './types.js';

export interface StubCall {
  readonly url: string;
  readonly body: unknown;
}

export interface StubGateway {
  readonly fetch: typeof globalThis.fetch;
  readonly calls: StubCall[];
  /** Map a task prompt to its id for script lookup. Prompts must be unique per run. */
  registerTask(prompt: string, taskId: string): void;
  /** Map a pinned candidate to its config name for script lookup. */
  registerConfig(candidate: string, configName: string): void;
}

function sse(events: StreamEvent[]): string {
  return `${events.map((event) => `data: ${JSON.stringify(event)}\n\n`).join('')}data: [DONE]\n\n`;
}

function errorBody(code: string, message: string): string {
  return JSON.stringify({ error: { code, message } });
}

/** First user text block: the task prompt the runner built the request from. */
function promptOf(request: RouteRequest): string | undefined {
  for (const message of request.messages) {
    if (message.role !== 'user') continue;
    for (const block of message.content) {
      if (block.type === 'text') return block.text;
    }
  }
  return undefined;
}

function toProfile(record: ReplayCatalogRecord): CandidateProfile {
  return {
    candidateId: record.candidateId,
    revision: record.revision ?? 'rev_eval000001',
    providerFamily: record.providerFamily,
    model: {
      model: record.model,
      unresolvedAlias: false,
      ...(record.modelRevision === undefined ? {} : { resolvedRevision: record.modelRevision }),
    },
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
    endpoints: { regions: ['eval-region'], providers: [record.providerFamily], allowsLocal: false },
    prices: record.prices,
    evidence: [{ kind: 'declared', source: 'eval-replay', observedAt: '2026-09-24T00:00:00Z' }],
    fixture: true,
  };
}

export function createStubGateway(scripts: ReplayScripts): StubGateway {
  const calls: StubCall[] = [];
  const promptToTask = new Map<string, string>();
  const candidateToConfig = new Map<string, string>();
  const attemptCounters = new Map<string, number>();

  const fetchImpl = (async (url: string, init?: RequestInit): Promise<Response> => {
    let body: unknown;
    try {
      body =
        init?.body !== undefined && typeof init.body === 'string'
          ? JSON.parse(init.body)
          : undefined;
    } catch {
      body = undefined;
    }
    calls.push({ url, body });
    if (url.endsWith('/v1/models') && (init?.method ?? 'GET') === 'GET') {
      return new Response(
        JSON.stringify({
          tenant: 'ten_eval00000001',
          revision: 'rev_eval000001',
          records: scripts.catalog.map(toProfile),
        }),
        { status: 200, headers: { 'content-type': 'application/json' } },
      );
    }
    if (url.endsWith('/v1/routes') && init?.method === 'POST') {
      const request = body as RouteRequest;
      const taskId = promptToTask.get(promptOf(request) ?? '');
      const configName = candidateToConfig.get(request.modelPin?.candidate ?? '');
      if (taskId === undefined || configName === undefined) {
        return new Response(
          errorBody('INVALID_REQUEST', 'no replay route: unknown task prompt or model pin'),
          {
            status: 400,
            headers: { 'content-type': 'application/json' },
          },
        );
      }
      const script = scripts.attempts[`${taskId}::${configName}::attempt1`];
      if (script === undefined) {
        return new Response(
          errorBody('INVALID_REQUEST', `no replay script for ${taskId}::${configName}::attempt1`),
          {
            status: 400,
            headers: { 'content-type': 'application/json' },
          },
        );
      }
      const decisionCore = script.route.decisionId.replace(/^dec_/, '');
      return new Response(
        JSON.stringify({
          decisionId: script.route.decisionId,
          candidateId: script.route.candidateId,
          ...(script.route.candidateRevision === undefined
            ? {}
            : { candidateRevision: script.route.candidateRevision }),
          selectedToolIds: [],
          rankedFallbacks: script.route.fallbacks ?? [],
          reasonCodes: script.route.reasonCodes ?? ['model_pinned'],
          dependencyVersions: { policy: 'pol_eval000001', catalog: 'rev_eval000001' },
          routingState: {
            stateVersion: 'v1',
            priorCandidate: script.route.candidateId,
            objective: (promptOf(request) ?? '').slice(0, 200),
            parentRevision: `pr_${decisionCore}`,
          },
          retention: { retained: false, reason: 'fresh_selection' },
        }),
        { status: 200, headers: { 'content-type': 'application/json' } },
      );
    }
    if (url.endsWith('/v1/invocations') && init?.method === 'POST') {
      const routeRequest = (body as { routeRequest?: RouteRequest })?.routeRequest;
      if (routeRequest === undefined) {
        return new Response(
          errorBody('INVALID_REQUEST', 'no replay invocation: missing routeRequest'),
          {
            status: 400,
            headers: { 'content-type': 'application/json' },
          },
        );
      }
      const taskId = promptToTask.get(promptOf(routeRequest) ?? '');
      const configName = candidateToConfig.get(routeRequest.modelPin?.candidate ?? '');
      if (taskId === undefined || configName === undefined) {
        return new Response(
          errorBody('INVALID_REQUEST', 'no replay invocation: unknown task prompt or model pin'),
          {
            status: 400,
            headers: { 'content-type': 'application/json' },
          },
        );
      }
      const key = `${taskId}::${configName}`;
      const count = (attemptCounters.get(key) ?? 0) + 1;
      attemptCounters.set(key, count);
      const script = scripts.attempts[`${key}::attempt${count}`];
      if (script === undefined) {
        return new Response(
          errorBody('INVALID_REQUEST', `no replay script for ${key}::attempt${count}`),
          {
            status: 400,
            headers: { 'content-type': 'application/json' },
          },
        );
      }
      return new Response(sse(script.events), {
        status: 200,
        headers: { 'content-type': 'text/event-stream' },
      });
    }
    return new Response(errorBody('INVALID_REQUEST', `stub gateway has no handler for ${url}`), {
      status: 404,
      headers: { 'content-type': 'application/json' },
    });
  }) as typeof globalThis.fetch;

  return {
    fetch: fetchImpl,
    calls,
    registerTask(prompt: string, taskId: string): void {
      promptToTask.set(prompt, taskId);
    },
    registerConfig(candidate: string, configName: string): void {
      candidateToConfig.set(candidate, configName);
    },
  };
}

// T040b multi-task turn driver. Boots the shipped headless profile with a
// generated patch overlay, then runs every --task sequentially on the single
// root agent (same session: later tasks are continuations of earlier ones).
// Prints one JSON `task-result` per task plus a final `run-result` with the
// session id (resume runs reuse it via the patch-pinned sessionId).
//
// This file is e2e tooling, executed as a spawned child process under the
// DSH tsx hook (TSX_TSCONFIG_PATH points at the DSH repo tsconfig, so bare
// `@deepseek-ai/*` imports resolve to source, exactly like CI's keyless
// smoke). It is NOT part of the connector package: tsconfig includes only
// src/, the boundary checker scans only src/, and vitest globs do not match
// e2e/. Upstream symbols are referenced structurally at runtime; nothing here
// ships to production.
//
// Usage:
//   node --import <tsx-esm> driver.ts --patch <patch> --task <t1> [--task <t2>...]

import { existsSync } from 'node:fs';
import { createUserMessage } from '@deepseek-ai/dsh-llm';

interface TaskResult {
  readonly type: 'task-result';
  readonly index: number;
  readonly ok: boolean;
  readonly output: string;
  readonly errorCode?: string;
  readonly turnEnds?: { readonly turn: number; readonly kind: string }[];
}

function usageOf(args: string[]): { patch?: string; tasks: string[] } {
  let patch: string | undefined;
  const tasks: string[] = [];
  for (let i = 0; i < args.length; i += 1) {
    if (args[i] === '--patch') {
      patch = args[i + 1];
      i += 1;
    } else if (args[i] === '--task') {
      if (args[i + 1] === undefined) throw new Error('driver: --task needs a value');
      tasks.push(args[i + 1] as string);
      i += 1;
    } else {
      throw new Error(`driver: unknown argument ${JSON.stringify(args[i])}`);
    }
  }
  if (patch === undefined) throw new Error('driver: --patch is required');
  if (tasks.length === 0) throw new Error('driver: at least one --task is required');
  return { patch, tasks };
}

// Resolve the upstream boot helper relative to the repo layout without
// hardcoding a machine path: <root>/integrations/deepseek-harness/e2e/ ->
// <root>/deepseek-harness/... Fail loudly when the layout differs.
const PRODUCTION_PROFILE_URL = new URL(
  '../../../deepseek-harness/packages/test-support/loader-smoke/tests/fixtures/production-profile.ts',
  import.meta.url,
);

async function main(): Promise<void> {
  const { patch, tasks } = usageOf(process.argv.slice(2));
  const { bootProductionProfile } = (await import(PRODUCTION_PROFILE_URL.href)) as {
    bootProductionProfile: (options: {
      binName: string;
      profile: string;
      overlayPaths: readonly string[];
    }) => Promise<unknown>;
  };
  const ctx = (await bootProductionProfile({
    binName: 'heimdall-e2e',
    profile: 'headless',
    overlayPaths: [patch],
  })) as {
    get: (name: string) => any;
    on: (event: string, handler: (...args: any[]) => unknown) => () => void;
  };
  try {
    const registry = ctx.get('agents');
    if (registry === undefined) throw new Error('driver: no agents service');
    if (registry.roots().length === 0) {
      await new Promise<void>((resolve) => {
        const dispose = ctx.on('agent/created', () => {
          dispose();
          resolve();
        });
      });
    }
    const roots = registry.roots();
    if (roots.length !== 1) throw new Error(`driver: expected exactly one root agent, found ${roots.length}`);
    const agent = roots[0] as {
      id: unknown;
      session: { id: string };
      followup: (message: unknown) => void;
      whenIdle: () => Promise<void>;
    };
    await agent.whenIdle();
    const sessions = ctx.get('sessions');

    for (let index = 0; index < tasks.length; index += 1) {
      const result = await runTask(ctx, agent, sessions, tasks[index] as string);
      console.log(JSON.stringify({ ...result, index }));
      if (!result.ok) {
        console.log(JSON.stringify({ type: 'run-result', sessionId: agent.session.id, ok: false }));
        process.exitCode = 1;
        return;
      }
    }
    console.log(JSON.stringify({ type: 'run-result', sessionId: agent.session.id, ok: true }));
  } finally {
    await sessionsFlush(ctx);
  }
}

async function sessionsFlush(ctx: { get: (name: string) => any }): Promise<void> {
  try {
    await (ctx as any)?.fiber?.dispose?.();
  } catch {
    // Disposal is best-effort; the turn results above are authoritative.
  }
}

async function runTask(
  ctx: {
    get: (name: string) => any;
    on: (event: string, handler: (...args: any[]) => unknown) => () => void;
  },
  agent: {
    session: { id: string };
    followup: (message: unknown) => void;
    whenIdle: () => Promise<void>;
  },
  sessions: { flush: (session: unknown) => Promise<void> } | undefined,
  task: string,
): Promise<Omit<TaskResult, 'index'>> {
  const message = createUserMessage({
    content: [{ type: 'text', text: task }],
    source: { kind: 'user' },
  });
  let received = false;
  let output = '';
  const turnEnds: { turn: number; kind: string }[] = [];
  let lastError: string | undefined;
  const disposeListener = ctx.on('session/event', (session: unknown, event: any) => {
    if ((session as { id?: string })?.id !== agent.session.id) return;
    if (!received) {
      if (event?.type !== 'agent/inbox/spliced') return;
      const inserted = event?.data?.inserted as { id?: string }[] | undefined;
      if (!inserted?.some((entry) => entry.id === (message as { id?: string }).id)) return;
      received = true;
    }
    if (event?.type === 'assistant/message') {
      const texts = (event?.data?.message?.content as { type?: string; text?: string }[] | undefined)
        ?.filter((block) => block.type === 'text')
        .map((block) => block.text ?? '');
      if (texts !== undefined && texts.length > 0) output = texts.join('');
    } else if (event?.type === 'turn/end') {
      const reason = event?.data?.reason as { kind?: string; error?: { code?: string } } | undefined;
      turnEnds.push({ turn: event?.data?.turn as number, kind: reason?.kind ?? 'unknown' });
      if (reason?.kind === 'error') lastError = reason?.error?.code ?? 'UNKNOWN';
    }
  });
  try {
    agent.followup(message);
    await agent.whenIdle();
  } finally {
    disposeListener();
  }
  await sessions?.flush(agent.session);
  if (!received) {
    return { type: 'task-result', ok: false, output, errorCode: 'TASK_NOT_RECEIVED', turnEnds };
  }
  if (lastError !== undefined) {
    return { type: 'task-result', ok: false, output, errorCode: lastError, turnEnds };
  }
  return { type: 'task-result', ok: true, output, turnEnds };
}

if (!existsSync(PRODUCTION_PROFILE_URL)) {
  throw new Error(
    `driver: upstream boot helper missing at ${PRODUCTION_PROFILE_URL.href} (unexpected repo layout)`,
  );
}

await main();

// Isolated executable checks (T041). Each attempt gets a fresh temp
// workspace holding the task prompt, harness files, and model output; the
// check command runs with cwd isolation, a scrubbed environment, no shell,
// and a kill timeout. Networked tasks never execute checks.
import { spawn } from 'node:child_process';
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import type { EvalCheckSpec, EvalTask } from './types.js';

export interface CheckResult {
  /** Workspace kept for audit under the run outDir when provided. */
  readonly workspace: string;
  readonly exitCode: number | null;
  readonly timedOut: boolean;
  readonly stdout: string;
  readonly stderr: string;
}

/** Environment allowlist for check processes. Secrets never cross this boundary. */
function scrubbedEnv(): Record<string, string> {
  const out: Record<string, string> = {};
  for (const [key, value] of Object.entries(process.env)) {
    if (value === undefined) continue;
    if (/KEY|TOKEN|SECRET|PASSWORD|CREDENTIAL/i.test(key)) continue;
    out[key] = value;
  }
  return out;
}

/** Materialize the task workspace. Returns its path. */
export function materializeWorkspace(
  task: EvalTask,
  modelOutput: string,
  baseDir?: string,
): string {
  const workspace = mkdtempSync(join(baseDir ?? tmpdir(), 'heimdall-eval-'));
  writeFileSync(join(workspace, 'TASK.md'), `${task.prompt}\n`);
  writeFileSync(join(workspace, 'model-output.txt'), modelOutput);
  const files = task.success.type === 'executable' ? (task.success.check?.files ?? {}) : {};
  for (const [name, content] of Object.entries(files)) {
    writeFileSync(join(workspace, name), content);
  }
  return workspace;
}

/** Run one check command. Never uses a shell; argv is passed directly. */
export function runCheck(
  spec: EvalCheckSpec,
  workspace: string,
): Promise<Omit<CheckResult, 'workspace'>> {
  const timeoutMs = spec.timeoutMs ?? 30000;
  return new Promise((resolve) => {
    const child = spawn(spec.command, [...(spec.args ?? [])], {
      cwd: workspace,
      env: scrubbedEnv(),
      stdio: ['ignore', 'pipe', 'pipe'],
      shell: false,
      timeout: timeoutMs,
    });
    let stdout = '';
    let stderr = '';
    child.stdout.on('data', (chunk) => {
      stdout += chunk.toString();
    });
    child.stderr.on('data', (chunk) => {
      stderr += chunk.toString();
    });
    child.on('error', (error) => {
      resolve({
        exitCode: null,
        timedOut: false,
        stdout,
        stderr: `${stderr}\nspawn failed: ${error.message}`,
      });
    });
    child.on('close', (code, signal) => {
      resolve({
        exitCode: code,
        timedOut: signal === 'SIGTERM',
        stdout,
        stderr,
      });
    });
  });
}

export type CheckOutcome =
  | { readonly ran: true; readonly passed: boolean; readonly result: CheckResult }
  | { readonly ran: false; readonly reason: string };

/**
 * Execute a task's success check after one attempt. Networked tasks never
 * execute: the sandbox cannot be honored here, so the outcome stays missing.
 * Rubric tasks have no executable check by definition.
 */
export async function executeCheck(
  task: EvalTask,
  modelOutput: string,
  workspacesDir?: string,
): Promise<CheckOutcome> {
  if (task.sandbox.network) {
    return { ran: false, reason: 'network-not-permitted' };
  }
  if (task.success.type !== 'executable') {
    return { ran: false, reason: 'rubric-task' };
  }
  // Workspaces materialize under the run outDir when given, so every attempt's
  // inputs stay auditable next to the report. Otherwise they use the OS temp
  // dir and are removed after the check runs.
  const workspace = materializeWorkspace(task, modelOutput, workspacesDir);
  const spec = task.success.check ?? {
    command: 'node',
    args: ['check.mjs'],
    kind: 'tests' as const,
  };
  const partial = await runCheck(spec, workspace);
  const result: CheckResult = { ...partial, workspace };
  if (workspacesDir === undefined) {
    try {
      rmSync(workspace, { recursive: true, force: true });
    } catch {
      // Best effort cleanup of the OS-temp workspace.
    }
  }
  return {
    ran: true,
    passed: result.exitCode === (spec.expectExit ?? 0) && !result.timedOut,
    result,
  };
}

/** Map a ran check to a T033 outcome label. */
export function checkLabel(task: EvalTask, passed: boolean): string {
  const kind =
    task.success.type === 'executable' ? (task.success.check?.kind ?? 'tests') : 'completion';
  if (kind === 'tests') return passed ? 'tests_passed' : 'tests_failed';
  return passed ? 'completed' : 'failed';
}

// T040b end-to-end runner. Boots the real DSH headless profile through the
// test-support driver (the same boot CI's keyless smoke uses) with the
// Heimdall live plugin, against the stub gateway, over a fixture workspace.
// Asserts task outcome, tool effects, durable route/tool log, and trace
// agreement per case. Keyless: no credentials, no network beyond loopback.
//
// This file is e2e tooling, executed directly by node (no dependencies, no
// imports of either workspace): it spawns the stub gateway and the driver as
// child processes and asserts on their observable output. It is NOT part of
// the connector package: the boundary checker scans only src/ imports,
// tsconfig includes only src/, and vitest globs do not match e2e/.
//
// Usage: node integrations/deepseek-harness/e2e/run.mjs [--case <name>...]
// Exit 0 when every selected case passes, 1 otherwise with a summary.

import { spawn } from 'node:child_process';
import {
  cpSync,
  existsSync,
  mkdirSync,
  mkdtempSync,
  readFileSync,
  readdirSync,
  rmSync,
  statSync,
  writeFileSync,
} from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { zstdDecompressSync } from 'node:zlib';

const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = resolve(HERE, '..', '..', '..');
const DSH = join(ROOT, 'deepseek-harness');
const LIVE_TS = join(ROOT, 'integrations', 'deepseek-harness', 'src', 'live.ts');
const DRIVER_TS = join(HERE, 'driver.ts');
const STUB_MJS = join(HERE, 'stub-gateway.mjs');
const TEMPLATE = join(ROOT, 'integrations', 'deepseek-harness', 'profiles', 'heimdall-v1.yml');
const TSX_ESM = join(DSH, 'node_modules', 'tsx', 'dist', 'esm', 'index.mjs');
const DSH_TSCONFIG = join(DSH, 'tsconfig.json');

const CANDIDATE = 'cand_production001';
const STUB_PORT = 8377;
const DRIVER_TIMEOUT_MS = 180_000;

function fail(message) {
  throw new Error(`e2e: ${message}`);
}

function checkLayout() {
  for (const [label, path] of [
    ['upstream checkout', DSH],
    ['tsx hook', TSX_ESM],
    ['upstream tsconfig', DSH_TSCONFIG],
    ['live plugin', LIVE_TS],
    ['driver', DRIVER_TS],
    ['stub gateway', STUB_MJS],
    ['patch template', TEMPLATE],
  ]) {
    if (!existsSync(path)) fail(`missing ${label} at ${path}`);
  }
  try {
    readFileSync(TEMPLATE, 'utf8');
  } catch (error) {
    fail(`cannot read patch template: ${String(error)}`);
  }
}

function forwardSlashes(path) {
  return path.replace(/\\/g, '/');
}

/** Per-run patch: template with the live plugin path baked absolute. */
function writePatch(world, sessionId) {
  // Git may check the template out with Windows line endings.
  const template = readFileSync(TEMPLATE, 'utf8').replaceAll('\r\n', '\n');
  const needle = "name: '../src/live.ts'";
  if (!template.includes(needle)) fail('patch template lost its live plugin entry');
  let patch = template.replace(needle, `name: '${forwardSlashes(LIVE_TS)}'`);
  if (sessionId !== undefined) {
    const anchor = '      - id: main\n';
    if (!patch.includes(anchor)) fail('patch template lost its agent roster entry');
    patch = patch.replace(anchor, `${anchor}        sessionId: ${sessionId}\n`);
  }
  // The driver owns the turn (followup + idle), so the CLI runner services
  // stay off: headless-startup needs launcher-provided cmdlineArgs, and an
  // enabled headless-runner would race the driver for the agent.
  patch += '\n- id: headless-startup\n  disabled: true\n\n- id: headless-runner\n  disabled: true\n';
  const path = join(world, 'heimdall-e2e.patch.yml');
  writeFileSync(path, patch);
  return path;
}

function waitForLine(child, text, timeoutMs) {
  return new Promise((resolvePromise, reject) => {
    let output = '';
    const timer = setTimeout(() => {
      reject(new Error(`timed out waiting for ${JSON.stringify(text)}`));
    }, timeoutMs);
    child.stdout.on('data', (chunk) => {
      output += chunk.toString();
      if (output.includes(text)) {
        clearTimeout(timer);
        resolvePromise();
      }
    });
    child.on('exit', (code) => {
      clearTimeout(timer);
      reject(new Error(`process exited ${code} before printing ${JSON.stringify(text)}; output:\n${output}`));
    });
  });
}

async function startStub(world, scenario, selectedTools) {
  const logPath = join(world, 'stub-requests.jsonl');
  const child = spawn(process.execPath, [STUB_MJS], {
    env: {
      ...process.env,
      STUB_PORT: String(STUB_PORT),
      STUB_CANDIDATE: CANDIDATE,
      STUB_SELECTED_TOOLS: selectedTools,
      STUB_SCENARIO: scenario,
      STUB_REQUEST_LOG: logPath,
      STUB_EXIT_AFTER: '120000',
    },
    stdio: ['ignore', 'pipe', 'pipe'],
  });
  let stderr = '';
  child.stderr.on('data', (chunk) => {
    stderr += chunk.toString();
  });
  try {
    await waitForLine(child, 'stub-gateway listening', 15_000);
  } catch (error) {
    child.kill('SIGKILL');
    fail(`stub gateway did not start: ${String(error)}; stderr:\n${stderr}`);
  }
  return { child, logPath, stderr: () => stderr };
}

function runDriver(world, patchPath, tasks, extraEnv) {
  return new Promise((resolvePromise) => {
    // Windows requires a file:// URL for --import (bare C:\ paths fail ESM loading).
    const args = ['--import', pathToFileURL(TSX_ESM).href, DRIVER_TS, '--patch', patchPath];
    for (const task of tasks) args.push('--task', task);
    const child = spawn(process.execPath, args, {
      cwd: join(world, 'workspace'),
      env: {
        ...process.env,
        TSX_TSCONFIG_PATH: DSH_TSCONFIG,
        DSH_HOME: join(world, 'dsh-home'),
        DSH_AGENTS_HOME: join(world, 'agents-home'),
        HEIMDALL_BASE_URL: `http://127.0.0.1:${STUB_PORT}`,
        HEIMDALL_API_KEY: 'test-key',
        HEIMDALL_WORKSPACE: join(world, 'workspace'),
        HEIMDALL_SESSIONS: join(world, 'sessions'),
        HEIMDALL_DSH_HOME: join(world, 'dsh-home'),
        HEIMDALL_AGENTS_HOME: join(world, 'agents-home'),
        ...extraEnv,
      },
      stdio: ['pipe', 'pipe', 'pipe'],
    });
    child.stdin.end();
    let stdout = '';
    let stderr = '';
    child.stdout.on('data', (chunk) => {
      stdout += chunk.toString();
    });
    child.stderr.on('data', (chunk) => {
      stderr += chunk.toString();
    });
    const timer = setTimeout(() => {
      child.kill('SIGKILL');
      resolvePromise({ exitCode: null, stdout, stderr: `${stderr}\n[e2e: driver timed out]` });
    }, DRIVER_TIMEOUT_MS);
    child.on('exit', (code) => {
      clearTimeout(timer);
      resolvePromise({ exitCode: code, stdout, stderr });
    });
  });
}

function sleep(ms) {
  return new Promise((resolvePromise) => setTimeout(resolvePromise, ms));
}

function findSessionFiles(sessionsDir) {
  const out = [];
  const walk = (dir) => {
    for (const entry of readdirSync(dir)) {
      const full = join(dir, entry);
      if (statSync(full).isDirectory()) walk(full);
      else if (entry.endsWith('.jsonl.zstd')) out.push(full);
    }
  };
  if (existsSync(sessionsDir)) walk(sessionsDir);
  return out;
}

function readSessionEvents(sessionFile) {
  const buf = readFileSync(sessionFile);
  const magic = Buffer.from([0x28, 0xb5, 0x2f, 0xfd]);
  const starts = [];
  for (let i = 0; i + 4 <= buf.length; i += 1) {
    if (buf[i] === magic[0] && buf[i + 1] === magic[1] && buf[i + 2] === magic[2] && buf[i + 3] === magic[3]) {
      starts.push(i);
    }
  }
  const events = [];
  for (let k = 0; k < starts.length; k += 1) {
    const end = k + 1 < starts.length ? starts[k + 1] : buf.length;
    let text = '';
    try {
      text = zstdDecompressSync(buf.subarray(starts[k], end)).toString();
    } catch {
      continue;
    }
    for (const line of text.split('\n')) {
      const trimmed = line.trim();
      if (trimmed.length === 0) continue;
      try {
        events.push(JSON.parse(trimmed));
      } catch {
        // Torn tail frame: ignore (runs that complete flush cleanly).
      }
    }
  }
  return events;
}

function readStubLog(logPath) {
  if (!existsSync(logPath)) return [];
  return readFileSync(logPath, 'utf8')
    .split('\n')
    .map((line) => line.trim())
    .filter((line) => line.length > 0)
    .map((line) => JSON.parse(line));
}

function parseDriverLines(stdout) {
  const tasks = [];
  let run = undefined;
  for (const line of stdout.split('\n')) {
    const trimmed = line.trim();
    if (!trimmed.startsWith('{')) continue;
    try {
      const record = JSON.parse(trimmed);
      if (record?.type === 'task-result') tasks.push(record);
      else if (record?.type === 'run-result') run = record;
    } catch {
      // Driver boot banners are not JSON; ignore.
    }
  }
  return { tasks, run };
}

function headerOf(events) {
  const record = events.find((event) => event?.type === 'request/header');
  return record?.data?.header;
}

function toolNames(header) {
  return (header?.tools ?? []).map((tool) => tool?.name).filter((name) => typeof name === 'string');
}

function callsOf(events, name) {
  return events.filter(
    (event) => event?.type === 'tool/call' && (name === undefined || event?.data?.name === name),
  );
}

function resultsOf(events) {
  return events.filter((event) => event?.type === 'tool/result');
}

function assert(condition, message) {
  if (!condition) fail(message);
}

function assertHeader(events, expectedTools) {
  const header = headerOf(events);
  assert(header !== undefined, 'missing request/header in session log');
  assert(header?.config?.provider === 'heimdall', `header provider is ${header?.config?.provider}`);
  assert(header?.config?.model === CANDIDATE, `header model is ${header?.config?.model}`);
  if (expectedTools !== undefined) {
    assert(
      JSON.stringify([...toolNames(header)].sort()) === JSON.stringify([...expectedTools].sort()),
      `header tools are ${JSON.stringify(toolNames(header))}, expected ${JSON.stringify(expectedTools)}`,
    );
  }
  return header;
}

async function setupWorld(fixtureFiles) {
  const world = mkdtempSync(join(tmpdir(), 'heimdall-e2e-'));
  const workspace = join(world, 'workspace');
  mkdirSync(workspace, { recursive: true });
  mkdirSync(join(world, 'sessions'), { recursive: true });
  for (const [name, content] of Object.entries(fixtureFiles)) {
    writeFileSync(join(workspace, name), content);
  }
  return { world, workspace };
}

const FIXTURE_NOTES = 'The vault code is 7-7-0-9.\nSecond line for context growth.\nThird line.\n';

async function caseNewTask() {
  const { world } = await setupWorld({ 'notes.txt': FIXTURE_NOTES });
  const patchPath = writePatch(world, 'e2e-new-task-001');
  const stub = await startStub(world, 'read-file', 'read');
  const run = await runDriver(world, patchPath, ['read notes.txt and report the vault code']);
  stub.child.kill('SIGKILL');
  await sleep(500);
  const newTaskSession = findSessionFiles(join(world, 'sessions'))[0];
  saveRecordings('new-task', world, run.stdout, newTaskSession, stub.logPath);
  assert(run.exitCode === 0, `driver exit ${run.exitCode}; stderr:\n${run.stderr}`);
  const { tasks } = parseDriverLines(run.stdout);
  assert(tasks.length === 1 && tasks[0].ok, `task failed: ${run.stdout.slice(-2000)}`);
  assert(tasks[0].output.includes('7-7-0-9'), `output misses vault code: ${tasks[0].output}`);
  const sessions = findSessionFiles(join(world, 'sessions'));
  assert(sessions.length === 1, `expected 1 session file, found ${sessions.length}`);
  const events = readSessionEvents(sessions[0]);
  assertHeader(events, ['read']);
  assert(callsOf(events, 'read').length >= 1, 'missing tool/call read');
  const results = resultsOf(events);
  assert(results.length >= 1 && results.every((event) => event?.data?.message?.isError !== true), 'tool/result missing or error');
  const stubLog = readStubLog(stub.logPath);
  assert(stubLog.filter((entry) => entry.path === '/v1/routes').length === 1, 'expected 1 route call');
  const invocations = stubLog.filter((entry) => entry.path === '/v1/invocations');
  assert(invocations.length === 2, `expected 2 invocations, saw ${invocations.length}`);
  assert(invocations[0].hasToolResult === false && invocations[1].hasToolResult === true, 'invocation tool-result sequence wrong');
}

async function caseContinuation() {
  const { world } = await setupWorld({ 'notes.txt': FIXTURE_NOTES });
  const patchPath = writePatch(world, 'e2e-continuation-001');
  const stub = await startStub(world, 'read-file', 'read');
  const run = await runDriver(world, patchPath, [
    'read notes.txt and report the vault code',
    'repeat the vault code back to me',
  ]);
  stub.child.kill('SIGKILL');
  await sleep(500);
  saveRecordings('continuation', world, run.stdout, findSessionFiles(join(world, 'sessions'))[0], stub.logPath);
  assert(run.exitCode === 0, `driver exit ${run.exitCode}; stderr:\n${run.stderr}`);
  const { tasks, run: runRecord } = parseDriverLines(run.stdout);
  assert(tasks.length === 2 && tasks.every((task) => task.ok), `tasks failed: ${run.stdout.slice(-2000)}`);
  const events = readSessionEvents(findSessionFiles(join(world, 'sessions'))[0]);
  const stubLog = readStubLog(stub.logPath);
  const routes = stubLog.filter((entry) => entry.path === '/v1/routes');
  assert(routes.length === 2, `expected 2 route calls (one per turn), saw ${routes.length}`);
  assert(
    routes[1].routingState?.priorCandidate === CANDIDATE,
    'second route lost the continuity prior',
  );
  const headers = events.filter((event) => event?.type === 'request/header');
  assert(headers.length >= 2, 'expected headers for both turns');
  assert(headers.every((event) => event?.data?.header?.config?.model === CANDIDATE), 'model changed across turns');
  assert(runRecord?.sessionId !== undefined, 'missing run session id');
}

async function caseReevaluation() {
  const { world } = await setupWorld({ 'notes.txt': FIXTURE_NOTES });
  const patchPath = writePatch(world, 'e2e-reevaluation-001');
  const stub = await startStub(world, 'read-file', 'read');
  const run = await runDriver(world, patchPath, ['read notes.txt', 'forget that file; say hello world']);
  stub.child.kill('SIGKILL');
  await sleep(500);
  saveRecordings('reevaluation', world, run.stdout, findSessionFiles(join(world, 'sessions'))[0], stub.logPath);
  assert(run.exitCode === 0, `driver exit ${run.exitCode}; stderr:\n${run.stderr}`);
  const { tasks } = parseDriverLines(run.stdout);
  assert(tasks.length === 2 && tasks.every((task) => task.ok), `tasks failed: ${run.stdout.slice(-2000)}`);
  const stubLog = readStubLog(stub.logPath);
  const routes = stubLog.filter((entry) => entry.path === '/v1/routes');
  assert(routes.length === 2, `expected a fresh route per distinct task, saw ${routes.length}`);
  const firstTexts = JSON.stringify(routes[0].userTexts ?? []);
  const secondTexts = JSON.stringify(routes[1].userTexts ?? []);
  assert(firstTexts.includes('read notes'), `first route lost its task: ${firstTexts}`);
  assert(secondTexts.includes('hello world'), `second route lost its task: ${secondTexts}`);
  // Fresh first route carries no continuity state; the second route carries
  // the first decision's prior forward.
  assert(routes[0].routingState === undefined, 'fresh first route unexpectedly carries routing state');
  assert(
    routes[1].routingState?.priorCandidate === CANDIDATE,
    `second route lost the continuity prior: ${JSON.stringify(routes[1].routingState)}`,
  );
}

async function caseToolOmission() {
  const { world } = await setupWorld({ 'notes.txt': FIXTURE_NOTES });
  const patchPath = writePatch(world, 'e2e-omission-001');
  const stub = await startStub(world, 'read-file', 'read,write');
  const run = await runDriver(world, patchPath, ['read notes.txt and report the vault code']);
  stub.child.kill('SIGKILL');
  await sleep(500);
  saveRecordings('tool-omission', world, run.stdout, findSessionFiles(join(world, 'sessions'))[0], stub.logPath);
  assert(run.exitCode === 0, `driver exit ${run.exitCode}; stderr:\n${run.stderr}`);
  const { tasks } = parseDriverLines(run.stdout);
  assert(tasks.length === 1 && tasks[0].ok, `task failed: ${run.stdout.slice(-2000)}`);
  const events = readSessionEvents(findSessionFiles(join(world, 'sessions'))[0]);
  assertHeader(events, ['read', 'write']);
  assert(callsOf(events).every((event) => ['read', 'write'].includes(event?.data?.name)), 'a non-selected tool was called');
}

async function caseContextGrowth() {
  const { world } = await setupWorld({ 'notes.txt': FIXTURE_NOTES });
  const patchPath = writePatch(world, 'e2e-growth-001');
  const stub = await startStub(world, 'read-file', 'read');
  const run = await runDriver(world, patchPath, [
    'read notes.txt and report the vault code',
    'repeat the vault code back to me',
    'repeat it once more, slowly',
  ]);
  stub.child.kill('SIGKILL');
  await sleep(500);
  saveRecordings('context-growth', world, run.stdout, findSessionFiles(join(world, 'sessions'))[0], stub.logPath);
  assert(run.exitCode === 0, `driver exit ${run.exitCode}; stderr:\n${run.stderr}`);
  const { tasks } = parseDriverLines(run.stdout);
  assert(tasks.length === 3 && tasks.every((task) => task.ok), `tasks failed: ${run.stdout.slice(-2000)}`);
  const stubLog = readStubLog(stub.logPath);
  const routes = stubLog.filter((entry) => entry.path === '/v1/routes');
  assert(routes.length === 3, `expected 3 route calls, saw ${routes.length}`);
  const sizes = routes.map((entry) => JSON.stringify(entry).length);
  assert(sizes[2] > sizes[0], `history did not grow across turns: ${sizes.join(',')}`);
  const events = readSessionEvents(findSessionFiles(join(world, 'sessions'))[0]);
  const headers = events.filter((event) => event?.type === 'request/header');
  assert(headers.every((event) => event?.data?.header?.config?.model === CANDIDATE), 'model changed as context grew');
}

async function caseNoEligible() {
  const { world } = await setupWorld({ 'notes.txt': FIXTURE_NOTES });
  const patchPath = writePatch(world, 'e2e-noeligible-001');
  const stub = await startStub(world, 'no-eligible', 'read');
  const run = await runDriver(world, patchPath, ['read notes.txt and report the vault code']);
  stub.child.kill('SIGKILL');
  await sleep(500);
  saveRecordings('no-eligible', world, run.stdout, findSessionFiles(join(world, 'sessions'))[0], stub.logPath);
  assert(run.exitCode === 1, `driver exit ${run.exitCode}, expected 1; stdout:\n${run.stdout.slice(-2000)}`);
  const { tasks } = parseDriverLines(run.stdout);
  assert(tasks.length === 1 && !tasks[0].ok, 'no-eligible turn unexpectedly succeeded');
  const sessions = findSessionFiles(join(world, 'sessions'));
  assert(sessions.length === 1, 'expected a session log even for the failed turn');
  const events = readSessionEvents(sessions[0]);
  assert(callsOf(events).length === 0, 'a tool executed without an eligible model');
  const stubLog = readStubLog(stub.logPath);
  assert(stubLog.some((entry) => entry.path === '/v1/routes'), 'gateway never saw the route');
  assert(!stubLog.some((entry) => entry.path === '/v1/invocations'), 'provider invoked without eligibility');
}

async function caseResume() {
  const { world } = await setupWorld({ 'notes.txt': FIXTURE_NOTES });
  const sessionsDir = join(world, 'sessions');
  const firstPatch = writePatch(world, 'e2e-resume-001');
  let stub = await startStub(world, 'read-file', 'read');
  const first = await runDriver(world, firstPatch, ['read notes.txt and report the vault code']);
  stub.child.kill('SIGKILL');
  await sleep(500);
  assert(first.exitCode === 0, `first driver exit ${first.exitCode}; stderr:\n${first.stderr}`);
  const firstParsed = parseDriverLines(first.stdout);
  const sessionId = firstParsed.run?.sessionId;
  assert(typeof sessionId === 'string' && sessionId.length > 0, 'missing first-run session id');
  // Second boot adopts the same session id over the same sessions dir: the
  // roster reuses the persisted log instead of starting a new session.
  const secondPatch = writePatch(world, sessionId);
  stub = await startStub(world, 'read-file', 'read');
  const second = await runDriver(world, secondPatch, ['what was the vault code?']);
  stub.child.kill('SIGKILL');
  await sleep(500);
  saveRecordings('resume', world, `${first.stdout}\n--- second boot ---\n${second.stdout}`, findSessionFiles(sessionsDir)[0], stub.logPath);
  assert(second.exitCode === 0, `second driver exit ${second.exitCode}; stderr:\n${second.stderr}`);
  const secondParsed = parseDriverLines(second.stdout);
  assert(secondParsed.tasks.length === 1 && secondParsed.tasks[0].ok, `resume task failed: ${second.stdout.slice(-2000)}`);
  assert(secondParsed.run?.sessionId === sessionId, 'resume landed in a different session');
  const sessions = findSessionFiles(sessionsDir);
  assert(sessions.length === 1, `expected 1 resumed session file, found ${sessions.length}`);
  const events = readSessionEvents(sessions[0]);
  const userTexts = events
    .filter((event) => event?.type === 'user/message')
    .map((event) => JSON.stringify(event?.data?.content ?? ''));
  assert(userTexts.some((text) => text.includes('vault code') && text.includes('read notes')), 'first task missing after resume');
  assert(userTexts.some((text) => text.includes('what was the vault code')), 'resume task missing');
  const turnEnds = events.filter((event) => event?.type === 'turn/end');
  assert(turnEnds.some((event) => event?.data?.turn === 1) && turnEnds.some((event) => event?.data?.turn === 2), 'turn 1+2 boundary missing');
  const headers = events.filter((event) => event?.type === 'request/header');
  assert(headers.every((event) => event?.data?.header?.config?.model === CANDIDATE), 'model changed across resume');
}

function saveRecordings(caseName, world, stdout, sessionFile, stubLogPath) {
  const dir = join(HERE, 'recordings', caseName);
  rmSync(dir, { recursive: true, force: true });
  mkdirSync(dir, { recursive: true });
  writeFileSync(join(dir, 'stdout.txt'), stdout);
  if (sessionFile !== undefined) cpSync(sessionFile, join(dir, 'session.v3.jsonl.zstd'));
  if (stubLogPath !== undefined && existsSync(stubLogPath)) {
    cpSync(stubLogPath, join(dir, 'stub-requests.jsonl'));
  }
}

const CASES = [
  ['new-task', caseNewTask],
  ['continuation', caseContinuation],
  ['reevaluation', caseReevaluation],
  ['tool-omission', caseToolOmission],
  ['context-growth', caseContextGrowth],
  ['no-eligible', caseNoEligible],
  ['resume', caseResume],
];

async function main() {
  checkLayout();
  const only = process.argv.slice(2).flatMap((arg, index, argv) => (arg === '--case' ? [argv[index + 1]] : []));
  const selected = CASES.filter(([name]) => only.length === 0 || only.includes(name));
  if (selected.length === 0) fail(`no cases match ${JSON.stringify(only)}`);
  const failed = [];
  for (const [name, runCase] of selected) {
    try {
      await runCase();
      console.log(`e2e PASS ${name}`);
    } catch (error) {
      console.log(`e2e FAIL ${name}: ${error instanceof Error ? error.stack ?? error.message : String(error)}`);
      failed.push(name);
    }
  }
  if (failed.length > 0) {
    console.log(`e2e ${selected.length - failed.length}/${selected.length} passed; failed: ${failed.join(', ')}`);
    process.exitCode = 1;
  } else {
    console.log(`e2e ${selected.length}/${selected.length} passed`);
  }
}

await main();

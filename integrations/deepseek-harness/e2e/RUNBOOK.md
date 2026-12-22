# DSH connector end-to-end runbook (T040b)

Real `headless`-profile turns through the Heimdall live plugin against a
stub gateway, over a fixture workspace. Keyless: no credentials, no network
beyond loopback. This proves the connector (routing, identity, tools,
recovery wiring); paid coding comparisons belong to evaluation tasks.

## Run it

```sh
pnpm e2e                       # all 7 cases, Windows and Linux
node integrations/deepseek-harness/e2e/run.mjs --case new-task   # one case
```

Prerequisites: the upstream checkout at `deepseek-harness/` with
dependencies installed (`pnpm --dir deepseek-harness install
--frozen-lockfile`) and built (`pnpm --dir deepseek-harness run
build:native-system`, then `build:lib:host`), Node 24. Each case takes ~30-60s (a full Loader boot
per driver run); the matrix takes ~5 minutes.

## How it works

- `e2e/stub-gateway.mjs` (plain node, no deps) serves canned
  `/v1/routes`, `/v1/models`, and `/v1/invocations` SSE scripts, logging
  every request as JSONL. Scenarios: `read-file` (route selects the
  configured tools; first invocation streams a `read` tool call, later ones a
  final answer) and `no-eligible` (every route fails `NO_ELIGIBLE_MODEL`).
  `STUB_SELECTED_TOOLS` overrides the selected set.
- `e2e/run.mjs` (plain node, no deps, no workspace imports) builds a temp
  world per case (fixture workspace, sessions dir, DSH home), generates a
  patch from `profiles/heimdall-v1.yml` with the live plugin path baked
  absolute, spawns the stub and the driver, then asserts on the driver
  stdout, the persisted session log, and the stub request log. Evidence lands
  in `e2e/recordings/<case>/` (gitignored regenerable artifacts).
- `e2e/driver.ts` boots the shipped headless profile through
  `bootProductionProfile` (the same helper CI's keyless smoke uses) and runs
  every `--task` sequentially on the single root agent — later tasks are
  continuations in the same session. A roster-pinned `sessionId` resumes one
  persisted session across two boots.

## The case matrix

| Case | Tasks | What must agree |
| --- | --- | --- |
| new-task | read notes, report code | exit 0; output has the code; header names `heimdall/cand_production001` with tools exactly `[read]`; `tool/call` + ok `tool/result`; 1 route, 2 invocations (tool call, then answer with history) |
| continuation | read, then repeat back | 2 routes; second carries the continuity prior; same model both turns |
| reevaluation | read, then an unrelated ask | fresh route per distinct task (no digest reuse); second route names the new task and carries the prior |
| tool-omission | read (stub selects read+write) | header tools exactly `{read, write}`; no non-selected call executes |
| context-growth | three asks | 3 routes with growing request bodies; same model throughout |
| no-eligible | read (stub refuses) | exit 1; turn error; zero `tool/call`; routes seen, zero invocations |
| resume | read, reboot, ask again | one session file holds both tasks with turn 1+2 boundaries; same model |

## Boot path (load-bearing)

Use the driver boot. Raw `dsh` CLI boots at `ddefc45` break ALL tool
execution — `ctx.tools[TOOL_RUNTIME_SCHEDULER]` is undefined at dispatch —
reproduced with first-party-shaped mock adapters calling `bash`, so it is
not connector behavior. Probe evidence points at duplicate
`@deepseek-ai/dsh-tools` module instances in CLI boots (service entries
resolve to built `lib/`, tsx in-file imports to `src/`, splitting the
scheduler's unique symbol). Driver boots (`headless-driver.ts` with
`TSX_TSCONFIG_PATH` set to the upstream tsconfig, uniform `src/`
resolution) execute tools correctly. No upstream core edits were made; if the
CLI boot is fixed upstream, re-run this matrix through `dsh` before relying
on it.

Related details the matrix established:

- The loop claims the inbox batch immediately before assembling
  (`agent/inbox/claimed` precedes `system-prompt/assemble` per step), so the
  live plugin captures pending input there — not at pre-step, which runs
  after assembly.
- Request derivation projects tool results into `role: 'tool'` text
  messages; the adapter maps assistant reasoning to text and each assistant
  tool call to its own correlated message, because native requests carry no
  reasoning/tool-call blocks. Full structural tool history is a known V1
  limitation (see the connector README).
- Assemble-time failures (e.g. route refusal) flatten to `UNKNOWN` turn
  errors: the loop `instanceof`-checks its own `LlmError`, which a
  structural external error cannot satisfy. In-bounds adapter failures keep
  their codes via in-band finishes.
- The session-title auxiliary flow targets the Heimdall route and is loudly
  declined (`UNSUPPORTED_OPTION` on `purpose`), falling back to the heuristic
  title without affecting the turn.

## CI

The `e2e` job runs this matrix on ubuntu and Windows after installing both
workspaces and building the harness. It needs no credentials and no Postgres (the stub replaces the
gateway; no durability beyond the temp session dir is exercised).

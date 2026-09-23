# @heimdall/dsh-connector

External DeepSeek Harness provider plugin (T037). Routes model selection
through the Heimdall gateway before the DSH request header is logged, then
invokes the prepared candidate through `@heimdall/sdk` and normalizes the
stream into DSH chunks.

## What it does

- **Prepare-before-log**: `installForAgent` hooks `system-prompt/assemble`
  (reads pending input, prepares one Heimdall route) and `agent/request`
  (replaces provider/model with `heimdall`/`<candidateId>` before
  `prepareCall`). Register before any existing model-selection plugin:
  outermost waterfall wins.
- **Identity without relabelling**: the adapter invokes with a strict pin to
  the prepared candidate, so the gateway fails loudly instead of switching.
  Request context, header, and assistant metadata always name the prepared
  candidate. `resolveModel` reports the candidate's actual catalog
  capabilities (context window, verified input modalities); no adapter
  defaults are declared, preserving provider defaults.
- **Retention without re-selecting**: identical pending input plus visible
  tools reuse the stored decision (digest match); changed input, new
  sessions, and explicit non-Heimdall pins behave accordingly. Caller routing
  state is stored locally with parent-revision checks; stale updates are
  rejected, never overwrite.
- **Stream normalization**: text/reasoning deltas, fragmented tool-call
  arguments (raw JSON end-to-end, assembled at `block-end`), usage flushed
  before the terminal finish, `block-end` carrying assembled content (it is
  authoritative in the harness assembler), and replay state with response
  metadata only. Provider errors surface in-band with the delivered prefix;
  nothing is spliced or silently retried here. Empty completions become
  `EMPTY_RESPONSE`, never empty messages. Caller abort reaches the gateway
  request.
- **Explicit failures**: `stop`/`temperature` in `GenerateOptions`,
  non-text/tool-result content, image/file attachments, and unknown
  candidates throw `UNSUPPORTED_OPTION` (or the named code) instead of being
  silently dropped. DSH tool `sideEffect` defaults to `read` for Heimdall
  tool definitions, which require the field.

## Configuration

`apply(ctx, config)` validates and throws on gaps: `baseUrl` (http(s)),
`apiKey` (from the environment, never committed), `policyRef`.
`applicationProfile` defaults to `coding-agent`; `providerRoute` defaults to
`heimdall`. No schemastery dependency: validation is manual (documented
deviation). See `profiles/heimdall-v1.yml` for the versioned profile patch.

## Selected-tool assembly (T038)

Heimdall-selected definitions are applied before the log freeze by filtering
the waterfall-transformed assembly tools to exactly the selected ids
(`assembleSelectedTools`). The agent loop builds the durable header from that
returned assembly, so the log reconstructs precisely the model-visible set;
the same schema objects flow through, keeping descriptions consistent with
visibility. Empty selection is a valid firewall (no tools visible).

Deliberately not done via `ctx.tools.restrict()`: restrictions intersect
monotonically (reselection would need disposer juggling), there is no public
scoped-names accessor (scope-owned names throw as unknown globals), the
reserved `run_code` transport cannot be named, and empty allow-lists sit on
an undocumented edge. DSH execution validation (`resolveExecution`) is
untouched; instead the adapter refuses emitted names outside the selected
set (`HEIMDALL_UNSELECTED_TOOL`), so generated unselected names never reach
execution. Set `toolFiltering: 'passthrough'` to leave DSH visibility alone.

Reselection on tool-only change keeps the model: identical messages reuse
the stored candidate through a permissive pin (the gateway falls through to
normal ranking when it is ineligible). Non-native presentations are
mechanically filtered but recorded as gated: end-to-end PTC remains unproven.

## Caller-coordinated recovery (T039)

`agent/request-error` advances through the prepared ranked fallbacks with one
shared attempt sequence per session (`RecoveryTracker`). The install must be
registered before llm-retry/compaction handlers (outermost waterfall wins):
when the connector advances it returns `{kind:'retry'}` without delegating,
so inner owners never see the failure; every other path delegates, so exactly
one owner retries each failure:

- Pre-commit failure with fallbacks left (including `TIMEOUT`, which llm-retry
  treats as a retryable transient): advance, log the attempt, retry. No new
  gateway route call; the fallback comes from the prepared ranking.
- Committed prefix (adapter's first-content signal), cancellation (`ABORTED`,
  `CANCELLED`, or an aborted turn signal), exhausted fallbacks, duplicate
  delivery, or unknown decision: delegate, never retry. Post-content failures
  therefore never restart the answer transparently and tool calls cannot
  execute twice. A commit flag left by a successful turn is cleared at the
  next request, so it cannot poison a later turn's pre-content failure.
- Overflow (`CONTEXT_WINDOW_EXCEEDED`) and offload (`IMAGE_OFFLOAD_REQUIRED`)
  failures belong to compaction-basic and the image-offload plugin: delegated
  without recording, leaving their budgets and the fallback budget intact.
- Bound: one attempt per ranked candidate, recorded in the attempt log.

## Known limitations and deferred work

- Selected-tool assembly narrowing (restrict/PTC) belongs to T038; the
  adapter passes visible tools through mapped 1:1.
- Prepared-token invoke is deferred: identity is enforced by strict pin plus
  routing state, which is deterministic for identical inputs.
- No live DSH loop boot in tests: a faithful fake host implements the
  documented waterfall/registration semantics (T007 spike pattern).

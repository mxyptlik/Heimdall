# OpenAI-compatible adapters (T036)

Heimdall exposes two compatibility endpoints over the native pipeline:

- `POST /v1/chat/completions` — Chat Completions subset.
- `POST /v1/responses` — Responses subset.

Both translate the official-client shape to a native `RouteRequest` and then
run the exact native prepare → invoke pipeline (`handleInvocation`), so
authentication, tenant isolation, hard eligibility, budgets, idempotency, and
abort handling are identical to native. Compatibility never bypasses them:
a request the native pipeline rejects fails here too, mapped to an
official-shaped `{error: {message, type, code}}` body.

The machine-readable matrix lives in `apps/gateway/src/http/compat.ts` as
`COMPAT_MATRIX`; `test/compat-openai.test.ts` asserts every rejected field is
actually rejected by the translators.

## Supported fields

Chat Completions: `model`, `messages`, `tools` (function only), `tool_choice`
(`auto`/`none`), `response_format` (`json_object`, strict `json_schema`),
`max_tokens`/`max_completion_tokens` (at most one), `stream`.

Responses: `model`, `input` (string or message/function_call_output items),
`instructions` (becomes a leading system message), `tools`, `tool_choice`,
`text.format`, `max_output_tokens`, `stream`, `store: false`,
`background: false`.

## Rejected fields (fail with 400 UNSUPPORTED_OPTION, field named)

Sampling and advanced parameters (`temperature`, `top_p`, `n`, `stop`,
penalties, `logit_bias`, `logprobs`, `seed`, `service_tier`,
`parallel_tool_calls`, `reasoning_effort`, `modalities`, `audio`,
`prediction`, `metadata`, `user`), stateful behavior (`store: true`,
`background: true`, `previous_response_id`, `reasoning`), pinned function
`tool_choice`, and `message.name`.

## Fixed mappings and limitations

- `model` must be a Heimdall candidate ID (`cand_*`); it becomes a
  permissive pin (`allowFallback: true`), so an ineligible model falls
  through to normal ranking instead of failing. Unknown model names fail
  with 400; they are never silently ignored.
- `tool_choice: 'required'` is rejected; `auto` maps to enabled selection.
  Compat tools default to `sideEffect: 'read'`, `version: 'v1'`,
  non-essential. Execution stays caller-owned, as in native.
- Assistant `tool_calls` in history and null assistant content are rejected;
  send tool results as `role: 'tool'` messages (mapped with `tool_call_id`).
- Image parts require `https:` URLs and keep the hard modality requirement:
  with no image-verified candidate the request fails closed with 422
  `NO_ELIGIBLE_MODEL`. `data:` URLs are rejected.
- Policy and profile come from explicit server `compat` config
  (`policyRef`, `applicationProfile`); without it the endpoints fail instead
  of guessing. There is intentionally no per-request policy override.
- Non-stream post-commit failures map to 502: the delivered prefix is not
  returned as a completed answer. Streaming surfaces them as error frames
  after the committed prefix, matching native semantics.
- Retried idempotency keys are namespaced per endpoint shape
  (`compat-chat`, `compat-responses`), separate from native `invocations`.
- No separate SDK surface: use `POST` with any HTTP client or the SDK's
  generic `fetch` injection against these URLs.
- A clean-room client-project install is not part of this task's evidence;
  black-box inject plus real-socket tests against official-shaped fixtures
  serve instead.

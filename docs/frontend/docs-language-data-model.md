# Docs language data model (W06)

Date: 2026-09-28. Status: **W06 deliverable**. The source-of-truth metadata the docs
language switcher (W08) and every example (W09/W10) are generated from.

Everything below was read from the SDK source, not from task prose. Where a fact
could not be established from source it is marked **unknown** rather than guessed.

## 1. The languages, and what each one actually is

| Label shown to users | Kind                                           | Package         | Why it is labeled this way                                                                                          |
| -------------------- | ---------------------------------------------- | --------------- | ------------------------------------------------------------------------------------------------------------------- |
| **Python**           | Real SDK                                       | `heimdall-sdk`  | `sdk/python` exists, is tested with `unittest`, and declares version 1.0.0                                          |
| **Python (async)**   | **Variant of Python**, not a separate language | same package    | `AsyncHeimdallClient` ships in the same package; it is a usage variant, so it is an option _inside_ the Python pane |
| **TypeScript**       | Real SDK                                       | `@heimdall/sdk` | `sdk/typescript` exists, compiles, and declares version 1.0.0                                                       |
| **API (HTTP/cURL)**  | **Raw HTTP**, explicitly not an SDK            | —               | The canonical wire contract; it is the API option, not a third SDK                                                  |

**No other language exists.** There is no Go, Java, Ruby, PHP or C# SDK, and no
separate JavaScript package. A JavaScript usage would be the TypeScript package
compiled to JS; it is **not** claimed as a distinct SDK and no pane is created for it.

## 2. Package facts (from source)

| Fact                      | Python                               | TypeScript                          |
| ------------------------- | ------------------------------------ | ----------------------------------- |
| Package name              | `heimdall-sdk`                       | `@heimdall/sdk`                     |
| Version                   | **1.0.0**                            | **1.0.0**                           |
| Declared version constant | `SDK_VERSION`                        | `SDK_VERSION = '1.0.0'`             |
| License                   | Apache-2.0                           | (see `sdk/typescript/package.json`) |
| Runtime dependencies      | **none** (stdlib only)               | none beyond the contracts package   |
| Minimum runtime           | Python ≥ 3.10                        | Node/Next per the repo              |
| Published to a registry?  | **No**                               | **No**                              |
| Install today             | `python -m pip install ./sdk/python` | `npm install ./sdk/typescript`      |

**Publication status must be stated in every install block.** Neither package is on
PyPI or npm, so a bare `pip install heimdall-sdk` or `npm i @heimdall/sdk` would be a
false instruction. The docs say "not yet published; install from the repository".

## 3. Method surface (reconciled from both clients)

| Operation                 | Python                | TypeScript           | Notes                          |
| ------------------------- | --------------------- | -------------------- | ------------------------------ |
| Prepare a route (dry run) | `route(...)`          | `route(...)`         | No provider call               |
| Invoke                    | `invoke(...)`         | `invoke(...)`        | JSON aggregate or SSE stream   |
| Select tools              | `select_tools(...)`   | `selectTools(...)`   | Pure selection; never executes |
| Record an outcome         | `record_outcome(...)` | `recordOutcome(...)` | Consent-scoped                 |
| List models               | `list_models(...)`    | `listModels(...)`    | Tenant-safe projection         |
| Health                    | `health(...)`         | `health(...)`        | Liveness/readiness             |
| Cancel a stream           | `SseStream.cancel()`  | `stream.cancel()`    | Cooperative                    |

Naming convention: **snake_case in Python, camelCase in TypeScript.** The switcher
must change the method name, not just the surrounding syntax.

## 4. Response and error shapes

| Concept                 | Python                                                                       | TypeScript             |
| ----------------------- | ---------------------------------------------------------------------------- | ---------------------- |
| Success/failure wrapper | `SdkResponse[T]` = `SdkResult[T] \| SdkError`                                | `SdkResponse<T>` union |
| Discriminator           | `response.ok` (bool)                                                         | `result.ok`            |
| Success payload         | `response.value`                                                             | `result.value`         |
| Error payload           | `response.error` with `code`, `message`, `retryable`, `certainty`, `status`  | same fields            |
| Invocation result       | `status` is `completed` or `interrupted`; carries `candidateId` and `events` | identical envelope     |

Two rules every example must respect:

1. **`interrupted` is not success.** It preserves the delivered prefix and must never
   be shown as a completed answer.
2. **No blind retry after `uncertain`.** The attempt may already have been charged.

## 5. Streaming

| Aspect            | Behavior                                                                        |
| ----------------- | ------------------------------------------------------------------------------- |
| Python sync       | `invoke(request, stream=True)` returns an iterable `SseStream` with `cancel()`  |
| Python async      | `AsyncSseStream`, same semantics, `await stream.cancel()`                       |
| TypeScript        | `invoke(request, { stream: true })` returns an `SdkStream`                      |
| Wire              | `Accept: text/event-stream`, `data:` frames, terminal frame expected            |
| Cancellation      | Cooperative: checked before opening and between frames                          |
| Incomplete stream | A read that ends **without** a terminal frame is incomplete, not a clean finish |

## 6. Installation blocks (what the switcher must show per language)

**Python**

```bash
python -m pip install ./sdk/python      # not yet on PyPI
```

**TypeScript**

```bash
npm install ./sdk/typescript            # not yet on npm
```

**API**

```bash
# No install. Use the gateway's OpenAPI document at /openapi.json.
```

## 7. Availability rules for the switcher

- Python and TypeScript have equivalents for all six operations, so both panes are
  populated for route/invoke/tools/outcome/models/health.
- The **API** pane is populated for route/invoke/tools and shows the raw envelope.
- Where a language genuinely lacks an example, the pane **explains the absence**
  rather than fabricating code. No such gap is currently known for Python/TypeScript.
- The `async` variant appears only inside the Python pane and only where an async
  example adds information (invoke, stream, cancel).

## 8. What W06 did not do

- No SDK code changed; this is a metadata model.
- No new SDK invented.
- No publication attempted.
- Python examples are executed by the existing `unittest` suite; TypeScript examples
  are compiled. Wiring the docs examples to those suites is **W10**.

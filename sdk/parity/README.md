# SDK parity fixtures (T048)

Language-neutral fixtures both SDKs consume, so TypeScript/Python agreement is
asserted from both sides rather than assumed.

| File                    | Consumers                                                                                                                                                                                 |
| ----------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `error-mapping.v1.json` | `sdk/typescript/test/parity.test.ts` and `sdk/python/tests/test_client.py` map the same HTTP status/body cases to identical error codes, messages, retryability, certainty, and statuses. |

Stream event semantics reuse the language-neutral contract fixtures in
`packages/contracts/test/fixtures/invocation/`: both SDK test suites feed the
same fixture events through their SSE parsers as `data:` frames and assert the
parsed event sequences equal the fixtures.

Rules encoded by the cases:

- A parseable error body wins for code/message.
- `retryable` is derived from the HTTP status (`>= 500`), never from the body,
  so a 4xx cannot claim retryability.
- Unparseable bodies fall back to `INVALID_REQUEST` with `HTTP <status>`.
- Every mapped error carries `certainty: not_started` and the HTTP status.

Client-side conditions are covered in each suite directly because they cannot
be expressed as HTTP responses: cancellation maps to `CANCELLED` (499,
non-retryable) and timeouts map to `DEADLINE_EXCEEDED` (504, retryable).

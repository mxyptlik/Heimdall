# Grid A, openrouter, REAL

- Run at 2026-12-27 16:05 UTC; server code /workspaces/b-oc/apps/api
- Connection openrouter, model google/gemma-4-31b-it:free
- Provider requests counted: 4 used, 41 left; stop: the provider answered 429

| Cell | Result | Detail |
| --- | --- | --- |
| connect | works | HTTP 201 |
| list models | works | 328 listed, google/gemma-4-31b-it:free among them |
| plain reply | not proven | the provider answered 429; HTTP 429: {"error":{"message":"The provider is busy. Try again shortly. The provider said: Provider returned error","type":"invalid_request_error","param":null,"code":"PROVIDER_BUSY","billed":"no"}} |
| streamed reply | not proven | not asked after: the provider answered 429 |
| tool call | not proven | not asked after: the provider answered 429 |

| Vercel | refused: no card |
| OpenCode Zen | refused: no credit |

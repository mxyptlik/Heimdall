# Grid A, openrouter, REAL

- Run at 2026-12-27 16:02 UTC; server code /workspaces/b-oc/apps/api
- Connection openrouter, model nvidia/nemotron-3-ultra-550b-a55b:free
- Provider requests counted: 3 used, 42 left; stop: the provider answered 404

| Cell | Result | Detail |
| --- | --- | --- |
| connect | works | HTTP 201 |
| list models | works | 328 listed, nvidia/nemotron-3-ultra-550b-a55b:free among them |
| plain reply | fails | the provider answered 404; HTTP 502: {"error":{"message":"The provider did not accept the request. The provider said: Provider returned error","type":"api_error","param":null,"code":"PROVIDER_REFUSED","billed":"no"}} |
| streamed reply | not proven | not asked after: the provider answered 404 |
| tool call | not proven | not asked after: the provider answered 404 |

| Vercel | refused: no card |
| OpenCode Zen | refused: no credit |

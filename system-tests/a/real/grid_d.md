# Grid D, REAL

- Run at 2026-12-27 16:17 UTC; server code /workspaces/b-oc/apps/api
- Decision model: none
- The server also has the Google key (GOOGLE_API_KEY): without it "auto" does not use a Google connection at all
- Workspace list (auto chooses from these): google/gemini-3.1-flash-lite, nvidia/nemotron-3-ultra-550b-a55b:free
- openrouter requests counted: 13 used, 32 left
- google requests counted: 6 used, 4 left
- Stopped: openrouter: another model was asked for; google gemini-3.1-flash-lite: the provider answered 400

| Cell | Result | Detail |
| --- | --- | --- |
| openrouter: connect | works | HTTP 201 |
| google: connect | works | HTTP 201 |
| openrouter: list models | works | nvidia/nemotron-3-ultra-550b-a55b:free |
| google: list models | works | google/gemini-3.1-flash-lite |
| before the block | fails | decision model: None; picked None (None); attempts: none; HTTP 502; '{"error":{"message":"The provider did not accept the request. The provider said: Invalid JSON payload received. Unknown name \\"reasoning\\": Cannot find field.","type":"api_error","param":null,"code":"' |
| switch-over | not proven | no first answer; openrouter: another model was asked for; google gemini-3.1-flash-lite: the provider answered 400 |

| Vercel | refused: no card |
| OpenCode Zen | refused: no credit |

## Every provider call of this run (no headers; ids removed)

- google /v1beta/models model : HTTP 200
  - sent: ``
- google /v1beta/openai/chat/completions model gemini-3.1-flash-lite: HTTP 400
  - sent: `{"model":"gemini-3.1-flash-lite","messages":[{"role":"user","content":"Translate into French: 'The bakery on Plum Street opens at seven.'"}],"max_tokens":2000,"reasoning":{"effort":"low"}}`
  - reply: `[{ "error": { "code": 400, "message": "Invalid JSON payload received. Unknown name \"reasoning\": Cannot find field.", "status": "INVALID_ARGUMENT", "details": [ { "@type": "type.googleapis.com/google.rpc.BadRequest", "fieldViolations": [ { "description": "Invalid JSON payload received. Unknown name \"reasoning\": Cannot find field." } ] } ] } } ]`

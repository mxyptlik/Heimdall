# Grid D, REAL

- Run at 2026-12-27 16:26 UTC; server code /workspaces/b-oc/apps/api
- Decision model: none
- The server also has the Google key (GOOGLE_API_KEY): without it "auto" does not use a Google connection at all
- Workspace list (auto chooses from these): google/gemini-3.1-flash-lite, nvidia/nemotron-3-ultra-550b-a55b:free
- openrouter requests counted: 13 used, 32 left
- google requests counted: 10 used, 0 left
- Stopped: openrouter: another model was asked for

| Cell | Result | Detail |
| --- | --- | --- |
| openrouter: connect | works | HTTP 201 |
| google: connect | works | HTTP 201 |
| openrouter: list models | works | nvidia/nemotron-3-ultra-550b-a55b:free |
| google: list models | works | google/gemini-3.1-flash-lite |
| before the block | works | decision model: None; picked google/gemini-3.1-flash-lite (strongest_below_pass_mark); attempts: openrouter/google/gemini-3.1-flash-lite released cost 0.000000000 tokens None/None, google-ai-studio/google/gemini-3.1-flash-lite settled cost 0.000329250 tokens 15/217; HTTP 200; 'Voici la traduction :\n\n« La boulangerie de la rue Plum ouvre à sept heures. »' |
| switch-over | fails | google-ai-studio paused; then None answered; the paused one was asked again: False; decision model: None; picked None (None); attempts: none; HTTP 503; '{"error":{"message":"No connection can serve any of the allowed models (google/gemini-3.1-flash-lite, nvidia/nemotron-3-ultra-550b-a55b:free). No connection can serve this request: openrouter (resting' openrouter: another model was asked for |

| Vercel | refused: no card |
| OpenCode Zen | refused: no credit |

## Every provider call of this run (no headers; ids removed)

- google /v1beta/models model : HTTP 200
  - sent: ``
- google /v1beta/openai/chat/completions model gemini-3.1-flash-lite: HTTP 200
  - sent: `{"model":"gemini-3.1-flash-lite","messages":[{"role":"user","content":"Translate into French: 'The bakery on Plum Street opens at seven.'"}],"max_tokens":2000,"reasoning_effort":"low"}`

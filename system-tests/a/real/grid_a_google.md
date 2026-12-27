# Grid A, google, REAL

- Run at 2026-12-27 16:04 UTC; server code /workspaces/b-oc/apps/api
- Connection google-ai-studio, model google/gemini-3.1-flash-lite
- Provider requests counted: 4 used, 6 left; stop: none

| Cell | Result | Detail |
| --- | --- | --- |
| connect | works | HTTP 201 |
| list models | works | 20 listed, google/gemini-3.1-flash-lite among them |
| plain reply | works | 'Hello, it is nice to meet you.'; served gemini-3.1-flash-lite; tokens in/out 8/9; cost 0.000015500 (calculated; expected 0.0000155); billing ['None'] |
| streamed reply | works | 'Hello, it is a pleasure to meet you!'; served gemini-3.1-flash-lite; tokens in/out 8/10; cost 0.000017000 (calculated; expected 0.000017); billing ['None'] |
| tool call | works | 'tool call get_weather({"city":"Lisbon"})'; served gemini-3.1-flash-lite; tokens in/out 59/17; cost 0.000040250 (calculated; expected 0.00004025); billing ['None'] |

| Vercel | refused: no card |
| OpenCode Zen | refused: no credit |

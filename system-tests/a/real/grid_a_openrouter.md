# Grid A, openrouter, REAL

- Run at 2026-12-27 16:16 UTC; server code /workspaces/b-oc/apps/api
- Connection openrouter, model nvidia/nemotron-3-ultra-550b-a55b:free
- Provider requests counted: 13 used, 32 left; stop: none
- Models tried, one call each:
-   nvidia/nemotron-3-ultra-550b-a55b:free: plain reply: fails (provider HTTP 404)
-   z-ai/glm-5.3:free: plain reply: not proven (provider HTTP 429)
-   google/gemma-4-31b-it:free: Heimdall made no provider call: HTTP 429: {"error":{"message":"Every connection that can serve google/gemma-4-31b-it:free is waiting out a rate limit. Try again shortly.","type":"invalid_request_error","param":null,"code":"PROVIDER_
-   google/gemma-4-31b-it:free: plain reply: not proven (provider HTTP 429)
-   prime-intellect/intellect-4:free: Heimdall made no provider call: HTTP 429: {"error":{"message":"Every connection that can serve prime-intellect/intellect-4:free is waiting out a rate limit. Try again shortly.","type":"invalid_request_error","param":null,"code":"PRO
-   prime-intellect/intellect-4:free: plain reply: not proven (provider HTTP 429)
-   liquid/lfm-3-1.7b:free: Heimdall made no provider call: HTTP 429: {"error":{"message":"Every connection that can serve liquid/lfm-3-1.7b:free is waiting out a rate limit. Try again shortly.","type":"invalid_request_error","param":null,"code":"PROVIDER_BUSY
-   liquid/lfm-3-1.7b:free: plain reply: works (provider HTTP 200)
-   particle-ai/particle-1:free: streamed reply: not proven (provider HTTP 429)
-   recursive/flint-v1.1:free: Heimdall made no provider call: HTTP 429: {"error":{"message":"Every connection that can serve recursive/flint-v1.1:free is waiting out a rate limit. Try again shortly.","type":"invalid_request_error","param":null,"code":"PROVIDER_B
-   recursive/flint-v1.1:free: streamed reply: works (provider HTTP 200)
-   scaledown/toolcall:free: tool call: fails (provider HTTP 502)
-   nvidia/nemotron-3.5-lightning:free: Heimdall made no provider call: HTTP 503: {"error":{"message":"No connection can serve nvidia/nemotron-3.5-lightning:free. No connection can serve this request: openrouter (resting): OpenRouter is resting after a recent failure..","
-   nvidia/nemotron-3.5-lightning:free: tool call: works (provider HTTP 200)

| Cell | Result | Detail |
| --- | --- | --- |
| connect | works | HTTP 201 |
| list models | works | 328 listed, nvidia/nemotron-3-ultra-550b-a55b:free among them |
| plain reply | works | liquid/lfm-3-1.7b:free: "Hello, I hope you're doing well!"; served liquid/lfm-3-1.7b:free; tokens in/out 17/259; cost 0.000000000 (response; expected price 0); billing ['None'] |
| streamed reply | works | recursive/flint-v1.1:free: 'Hello, world.'; served recursive/flint-v1.1:free; tokens in/out 9/162; cost 0.000000000 (response; expected price 0); billing ['None'] |
| tool call | works | nvidia/nemotron-3.5-lightning:free: 'tool call get_weather({"city": "Lisbon"})'; served nvidia/nemotron-3.5-lightning:free; tokens in/out 282/40; cost 0.000000000 (response; expected price 0); billing ['None'] |

| Vercel | refused: no card |
| OpenCode Zen | refused: no credit |

## Every provider call of this run (no headers; ids removed)

- openrouter /api/v1/chat/completions model nvidia/nemotron-3-ultra-550b-a55b:free: HTTP 404
  - sent: `{"model":"nvidia/nemotron-3-ultra-550b-a55b:free","messages":[{"role":"user","content":"Say hello in one short sentence."}],"max_tokens":2000,"provider":{"max_price":{"prompt":0.0,"completion":0.0,"request":0},"data_collection":"allow"}}`
  - reply: `{"error":{"message":"Provider returned error","code":404,"metadata":{"raw":"{\"status\":404,\"title\":\"Not Found\",\"detail\":\"Function '[id]': Not found for account '[id]'\"}","provider_name":"Nvidia","is_byok":false}},"user_id":"[id]"}`
- openrouter /api/v1/chat/completions model z-ai/glm-5.3:free: HTTP 429
  - sent: `{"model":"z-ai/glm-5.3:free","messages":[{"role":"user","content":"Say hello in one short sentence."}],"max_tokens":2000,"provider":{"max_price":{"prompt":0.0,"completion":0.0,"request":0},"data_collection":"allow"}}`
  - reply: `{"error":{"message":"Provider returned error","code":429,"metadata":{"raw":"z-ai/glm-5.3:free is temporarily rate-limited upstream. Please retry shortly, or add your own provider key to use your own limits: https://openrouter.ai/workspaces/default/byok","provider_name":"Decart","is_byok":false,"provider_error_code":"overloaded","limit_source":"upstream_provider_shared_pool","remedy_hint":"Retry shortly, add your own provider key to use your own limits (https://openrouter.ai/workspaces/default/byok), or route to another provider with provider routing: https://openrouter.ai/docs/features/provider-routing.","retry_after_seconds":5,"retry_after_seconds_raw":5,"headers":{"Retry-After":"5"}}},"user_id":"[id]"}`
- openrouter /api/v1/chat/completions model google/gemma-4-31b-it:free: HTTP 429
  - sent: `{"model":"google/gemma-4-31b-it:free","messages":[{"role":"user","content":"Say hello in one short sentence."}],"max_tokens":2000,"provider":{"max_price":{"prompt":0.0,"completion":0.0,"request":0},"data_collection":"allow"}}`
  - reply: `{"error":{"message":"Provider returned error","code":429,"metadata":{"raw":"google/gemma-4-31b-it:free is temporarily rate-limited upstream. Please retry shortly, or add your own provider key to use your own limits: https://openrouter.ai/workspaces/default/byok","provider_name":"Google AI Studio","is_byok":false,"provider_error_code":"429","limit_source":"upstream_provider_shared_pool","remedy_hint":"Retry shortly, add your own provider key to use your own limits (https://openrouter.ai/workspaces/default/byok), or route to another provider with provider routing: https://openrouter.ai/docs/features/provider-routing."}},"user_id":"[id]"}`
- openrouter /api/v1/chat/completions model prime-intellect/intellect-4:free: HTTP 429
  - sent: `{"model":"prime-intellect/intellect-4:free","messages":[{"role":"user","content":"Say hello in one short sentence."}],"max_tokens":2000,"provider":{"max_price":{"prompt":0.0,"completion":0.0,"request":0},"data_collection":"allow"}}`
  - reply: `{"error":{"message":"Provider returned error","code":429,"metadata":{"raw":"prime-intellect/intellect-4:free is temporarily rate-limited upstream. Please retry shortly, or add your own provider key to use your own limits: https://openrouter.ai/workspaces/default/byok","provider_name":"PrimeIntellect","is_byok":false,"provider_error_code":"rate_limited","limit_source":"upstream_provider_shared_pool","remedy_hint":"Retry shortly, add your own provider key to use your own limits (https://openrouter.ai/workspaces/default/byok), or route to another provider with provider routing: https://openrouter.ai/docs/features/provider-routing.","retry_after_seconds":1,"retry_after_seconds_raw":1,"headers":{"Retry-After":"1"}}},"user_id":"[id]"}`
- openrouter /api/v1/chat/completions model liquid/lfm-3-1.7b:free: HTTP 200
  - sent: `{"model":"liquid/lfm-3-1.7b:free","messages":[{"role":"user","content":"Say hello in one short sentence."}],"max_tokens":2000,"provider":{"max_price":{"prompt":0.0,"completion":0.0,"request":0},"data_collection":"allow"}}`
- openrouter /api/v1/chat/completions model particle-ai/particle-1:free: HTTP 429
  - sent: `{"model":"particle-ai/particle-1:free","messages":[{"role":"user","content":"Say hello in one short sentence."}],"stream":true,"stream_options":{"include_usage":true},"max_tokens":2000,"provider":{"max_price":{"prompt":0.0,"completion":0.0,"request":0},"data_collection":"allow"}}`
  - reply: `{"error":{"message":"Provider returned error","code":429,"metadata":{"raw":"particle-ai/particle-1:free is temporarily rate-limited upstream. Please retry shortly, or add your own provider key to use your own limits: https://openrouter.ai/workspaces/default/byok","provider_name":"Particle AI","is_byok":false,"provider_error_code":"fleet_capacity_exhausted","limit_source":"upstream_provider_shared_pool","remedy_hint":"Retry shortly, add your own provider key to use your own limits (https://openrouter.ai/workspaces/default/byok), or route to another provider with provider routing: https://openrouter.ai/docs/features/provider-routing.","retry_after_seconds":1,"retry_after_seconds_raw":1,"headers":{"Retry-After":"1"}}},"user_id":"[id]"}`
- openrouter /api/v1/chat/completions model recursive/flint-v1.1:free: HTTP 200
  - sent: `{"model":"recursive/flint-v1.1:free","messages":[{"role":"user","content":"Say hello in one short sentence."}],"stream":true,"stream_options":{"include_usage":true},"max_tokens":2000,"provider":{"max_price":{"prompt":0.0,"completion":0.0,"request":0},"data_collection":"allow"}}`
- openrouter /api/v1/chat/completions model scaledown/toolcall:free: HTTP 502
  - sent: `{"model":"scaledown/toolcall:free","messages":[{"role":"user","content":"What is the weather in Lisbon? Use the get_weather tool."}],"tools":[{"type":"function","function":{"name":"get_weather","description":"Today's weather in a city","parameters":{"type":"object","properties":{"city":{"type":"string"}},"required":["city"]}}}],"max_tokens":2000,"provider":{"max_price":{"prompt":0.0,"completion":0.0,"request":0},"data_collection":"allow"}}`
  - reply: `{"error":{"message":"Provider returned error","code":502,"metadata":{"raw":"error code: 502\n","provider_name":"ScaleDown","is_byok":false}},"user_id":"[id]"}`
- openrouter /api/v1/chat/completions model nvidia/nemotron-3.5-lightning:free: HTTP 200
  - sent: `{"model":"nvidia/nemotron-3.5-lightning:free","messages":[{"role":"user","content":"What is the weather in Lisbon? Use the get_weather tool."}],"tools":[{"type":"function","function":{"name":"get_weather","description":"Today's weather in a city","parameters":{"type":"object","properties":{"city":{"type":"string"}},"required":["city"]}}}],"max_tokens":2000,"provider":{"max_price":{"prompt":0.0,"completion":0.0,"request":0},"data_collection":"allow"}}`

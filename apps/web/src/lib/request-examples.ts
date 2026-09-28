export interface ExampleRequest {
  applicationProfile: string;
  policyRef: string;
  prompt: string;
}

export function routePayload(request: ExampleRequest) {
  return {
    applicationProfile: request.applicationProfile,
    policyRef: request.policyRef,
    messages: [{ role: 'user', content: [{ type: 'text', text: request.prompt }] }],
  };
}

/** POSIX/Git Bash quoting preserves apostrophes, command substitutions and newlines as data. */
export function routeCurl(request: ExampleRequest): string {
  const body = JSON.stringify(routePayload(request), null, 2).replaceAll("'", "'\"'\"'");
  return `curl "$HEIMDALL_BASE_URL/v1/routes" \\\n  -H "Authorization: Bearer $HEIMDALL_API_KEY" \\\n  -H "Content-Type: application/json" \\\n  -d '${body}'`;
}

/** Only non-secret request fields are accepted. Credentials always come from environment variables. */
export function sdkExamples(request: ExampleRequest, mode: 'route' | 'json' | 'stream') {
  const json = JSON.stringify(routePayload(request), null, 2);
  const tsCall =
    mode === 'route'
      ? 'await client.route(request)'
      : `await client.invoke(request, { stream: ${mode === 'stream'}, idempotencyKey: crypto.randomUUID() })`;
  const pyCall =
    mode === 'route'
      ? 'client.route(request)'
      : `client.invoke(request, ${mode === 'stream' ? 'stream=True, ' : ''}idempotency_key=str(uuid.uuid4()))`;
  const typescript = `import { HeimdallClient, type RouteRequest } from '@heimdall/sdk';

const client = new HeimdallClient({ baseUrl: process.env.HEIMDALL_BASE_URL!, apiKey: process.env.HEIMDALL_API_KEY! });
const request = ${json} satisfies RouteRequest;
const response = ${tsCall};
${
  mode === 'stream'
    ? `if ('ok' in response) throw new Error('Expected a stream.');
let completed = false;
try {
  for await (const { event } of response) {
    if (event.kind === 'text') process.stdout.write(event.delta);
    if (event.kind === 'error') throw new Error(event.error.message);
    if (event.kind === 'finish') completed = event.reason === 'completed';
  }
} finally { await response.cancel(); }
if (!completed) console.error('Incomplete response. Check request activity before retrying.');`
    : `if (!('ok' in response)) throw new Error('Expected a JSON response.');
if (!response.ok) throw new Error(response.error.message);
${
  mode === 'route'
    ? 'console.log(response.value);'
    : `const result = response.value;
for (const event of result.events) if (event.kind === 'text') process.stdout.write(event.delta);
const complete = result.status === 'completed' && result.events.some(event => event.kind === 'finish' && event.reason === 'completed');
if (!complete) console.error('Incomplete response. Check request activity before retrying.');`
}`
}
`;
  const python = `import json
import os
import uuid
from heimdall_sdk import HeimdallClient

client = HeimdallClient(base_url=os.environ["HEIMDALL_BASE_URL"], api_key=os.environ["HEIMDALL_API_KEY"])
request = json.loads(${JSON.stringify(json)})
response = ${pyCall}
${
  mode === 'stream'
    ? `completed = False
try:
    for chunk in response:
        event = chunk.event
        if event.get("kind") == "text":
            print(event.get("delta", ""), end="")
        if event.get("kind") == "error" or event.get("interrupted"):
            raise RuntimeError("Incomplete response. Check request activity before retrying.")
        if event.get("kind") == "finish":
            completed = event.get("reason") == "completed"
finally:
    response.cancel()
if not completed:
    print("\\nIncomplete response. Check request activity before retrying.")`
    : `if not response.ok:
    raise RuntimeError(f"{response.code}: {response.message}")
${
  mode === 'route'
    ? 'print(response.value)'
    : `result = response.value
for event in result["events"]:
    if event["kind"] == "text":
        print(event.get("delta", ""), end="")
complete = result["status"] == "completed" and any(event.get("kind") == "finish" and event.get("reason") == "completed" for event in result["events"])
if not complete:
    print("\\nIncomplete response. Check request activity before retrying.")`
}`
}
`;
  return [
    { id: 'python', label: 'Python', language: 'python', code: python },
    { id: 'typescript', label: 'TypeScript', language: 'typescript', code: typescript },
  ];
}

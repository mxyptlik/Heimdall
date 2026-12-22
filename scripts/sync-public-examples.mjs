// Embed executable source examples in authored docs; never read live credentials.
import { readFileSync, writeFileSync } from 'node:fs';
import { resolve } from 'node:path';

const root = resolve(import.meta.dirname, '..');
const example = (name) => readFileSync(resolve(root, 'content/examples', name), 'utf8').trim();
const fence = (lang, code) => `\n\n\`\`\`${lang}\n${code}\n\`\`\`\n\n`;
function replaceBody(path, body) {
  const file = resolve(root, path);
  const previous = readFileSync(file, 'utf8');
  const frontmatter = previous
    .match(/^---\r?\n[\s\S]*?\r?\n---/)[0]
    .replace(/updated: [^\r\n]+/, 'updated: 2026-09-27');
  writeFileSync(file, `${frontmatter}\n\n${body.trim()}\n`);
}

replaceBody(
  'content/docs/guides/quickstart-python.md',
  `# Python quickstart

Call Heimdall from your server and handle both a complete answer and an interrupted response.
You need an application-scoped Heimdall key, a published policy and a live-ready provider connection.

## Install from source

The SDK is not yet published to PyPI. From the repository root:${fence('bash', 'python -m pip install ./sdk/python')}
Set HEIMDALL_BASE_URL, HEIMDALL_API_KEY and HEIMDALL_POLICY_REF in your server environment.
Use the actual policy reference from your workspace. Never commit credentials or put them in a browser bundle.

## Make a request

The Python result has an ok flag. Success exposes value; failure exposes code, message,
retryable, certainty and status directly. It has no nested error member.
Generate one idempotency key for new work and keep that same key when recovering the same request.
${fence('python', example('python-first-request.py'))}
The selected model and its delivered events belong to the invocation result. An interrupted response
is not a completed answer. Check the activity record before deciding to make another paid call.

## Async

The async client is a thread-backed facade over the synchronous client. Instantiate it directly;
it does not implement an async context manager.${fence('python', example('python-async-request.py'))}
## Stream and cancel

Use stream=True to receive events incrementally. This complete example intentionally stops after
the first text fragment; your application can instead stop when its own user cancels.
${fence(
  'python',
  `import os
from heimdall_sdk import HeimdallClient

client = HeimdallClient(base_url=os.environ["HEIMDALL_BASE_URL"], api_key=os.environ["HEIMDALL_API_KEY"])
stream = client.invoke({
    "applicationProfile": "chat",
    "policyRef": os.environ["HEIMDALL_POLICY_REF"],
    "messages": [{"role": "user", "content": [{"type": "text", "text": "Explain caching."}]}],
}, stream=True)
for chunk in stream:
    if chunk.event.get("kind") == "text":
        print(chunk.event.get("delta", ""), end="")
        stream.cancel()
        break`,
)}
Cancellation keeps the delivered prefix. A stream without a successful finish remains incomplete.
See [streaming and retry safety](/docs/concepts/idempotency-and-streaming).

## Next steps

Use [recipes](/docs/guides/recipes) for coding agents, chat and RAG. If a call fails,
read its code and certainty before retrying; the [error reference](/docs/reference/errors) explains recovery.
`,
);

replaceBody(
  'content/docs/guides/quickstart-typescript.md',
  `# TypeScript quickstart

Use the SDK in your server-side application. Your browser should call your own server,
rather than receive a provider key or an application-scoped gateway secret.

## Use the workspace package

The SDK is not yet published to npm. Its current package is private and depends on
@heimdall/contracts through workspace resolution. A standalone npm install of the SDK folder
does not supply that dependency.

From this repository root, install the workspace and build its types:${fence('bash', 'pnpm install --frozen-lockfile\npnpm typecheck')}
Your server package in this workspace must declare @heimdall/sdk as a workspace dependency.
For another repository, use the repository packaging guide to build and supply both SDK and contracts
artifacts. Do not use a placeholder registry command as if a package has been released.

## Make a request

Set HEIMDALL_BASE_URL, HEIMDALL_API_KEY and HEIMDALL_POLICY_REF on your server.
The invoke method can return a stream or an aggregated result. Narrow that union, then
check ok before reading value. TypeScript errors use the error wrapper.
${fence('typescript', example('typescript-first-request.ts'))}
## Stream a response

This example stops after its first text fragment to demonstrate cancellation.
An error, refusal, cancellation or missing finish event must not be presented as success.
${fence(
  'typescript',
  `import { HeimdallClient } from '@heimdall/sdk';

const client = new HeimdallClient({
  baseUrl: process.env.HEIMDALL_BASE_URL!,
  apiKey: process.env.HEIMDALL_API_KEY!,
});
const stream = await client.invoke({
  applicationProfile: 'chat',
  policyRef: process.env.HEIMDALL_POLICY_REF!,
  messages: [{ role: 'user', content: [{ type: 'text', text: 'Explain caching.' }] }],
}, { stream: true, idempotencyKey: crypto.randomUUID() });
if (!(Symbol.asyncIterator in stream)) throw new Error('Expected a stream.');
for await (const chunk of stream) {
  if (chunk.event.kind === 'text') {
    process.stdout.write(chunk.event.delta);
    await stream.cancel();
    break;
  }
}`,
)}
## Continue building

Use [recipes](/docs/guides/recipes) for integration patterns and
[streaming and idempotency](/docs/concepts/idempotency-and-streaming) for retry boundaries.
`,
);

replaceBody(
  'content/docs/guides/recipes.md',
  `# Integration recipes

Heimdall owns model routing and optional tool selection. Your application owns its messages,
retrieval, agent loop and tool execution. Start from the [Python](/docs/guides/quickstart-python)
or [TypeScript](/docs/guides/quickstart-typescript) quickstart before adapting these patterns.

## Coding agents and selected tools

Supply the actual tools visible to your agent. Enabled selection requires a catalog, even when
that catalog is empty. A route decision returns selectedToolIds; an invocation result is a
different envelope and does not promise selectedToolIds on its final event.
${fence(
  'python',
  `import os
from heimdall_sdk import HeimdallClient

client = HeimdallClient(base_url=os.environ["HEIMDALL_BASE_URL"], api_key=os.environ["HEIMDALL_API_KEY"])
response = client.route({
    "applicationProfile": "coding-agent",
    "policyRef": os.environ["HEIMDALL_POLICY_REF"],
    "messages": [{"role": "user", "content": [{"type": "text", "text": "Explain this repository."}]}],
    "toolSelection": {"enabled": True, "catalog": []},
})
if not response.ok:
    raise RuntimeError(f"{response.code}: {response.message}")
print(response.value["selectedToolIds"])
print(response.value["routingState"])`,
)}
The empty catalog intentionally exposes no tools. Replace it with complete tool definitions from
your executor, following the API schema. Execute only allowed calls in your application.
Carry forward the returned routingState unchanged when continuing the same work. Do not create
a priorState.continuity field: that is not part of the canonical request.

## DeepSeek Harness

Use the repository's integrations/deepseek-harness connector and its runbook. Configure baseUrl,
apiKey and policyRef, and register routing before competing model-selection hooks.
The connector prepares the visible model and tool set before the harness records its request;
the harness remains the executor. Its supported first slice is text/native tools. Consult the
connector runbook for current driver boot commands and its explicit attachment and auxiliary-call limits.

## Chat and RAG

Choose the chat or rag application profile and omit toolSelection if tools are unnecessary.
For RAG, perform retrieval in your application, then send the assembled messages. Heimdall does not
fetch documents or run your retrieval pipeline. Your policy still constrains where the assembled
request may go and which models have sufficient context capacity.

## Existing OpenAI-compatible applications

Point an application that supports a custom server base URL at the gateway's OpenAI-compatible
endpoint and supply a Heimdall key. Configure its model/policy mapping using the gateway's
compatibility configuration. Support depends on the client's available custom-provider settings;
this does not imply a shipped connector for every application. Use the native API for routing reasons,
tool selection and caller-carried routing state.

## Retry safely

Reuse the same idempotency key for the same invocation. A key with a changed payload is a conflict.
Check retryable and certainty on an error; do not blindly resubmit an uncertain or interrupted call.
Bounded pre-content fallback is different from restarting an answer after visible output.

## Submit an outcome

Record an observation using an actual accepted label. Supply decision_id only when you have the
real decision identifier. Consent is explicit, and observations are not automatically trusted evaluations.
${fence(
  'python',
  `import os
from heimdall_sdk import HeimdallClient

client = HeimdallClient(base_url=os.environ["HEIMDALL_BASE_URL"], api_key=os.environ["HEIMDALL_API_KEY"])
response = client.record_outcome(
    event_key="coding-observation-1",
    label="tests_passed",
    payload={"test_command": "project test command", "exit_code": 0},
    consent=True,
)
if not response.ok:
    raise RuntimeError(f"{response.code}: {response.message}")`,
)}
See [activity and cost](/docs/concepts/activity-and-cost) and the
[API reference](/docs/reference) for the exact envelopes.
`,
);

const edits = [
  [
    'content/docs/getting-started.md',
    'The public site, documentation, console and mock billing are under construction. Billing and',
    'This pre-release includes the public site, documentation and account console. Live inference needs\na configured provider, active catalog and evidence that satisfies your policy. Billing and',
  ],
  [
    'content/docs/concepts/routing.md',
    'Remaining candidates are ranked with quality and evidence first; cost breaks\n   ties and never overrides a floor.',
    'Remaining eligible candidates are ranked by expected total cost using available\n   price and workload evidence. Cost never overrides a hard requirement.',
  ],
  [
    'content/docs/concepts/routing.md',
    'and why quality comes before cost.',
    'and how expected cost is ranked after hard requirements.',
  ],
  [
    'content/docs/concepts/policies.md',
    'Rollback selects an earlier version\nwithout rewriting history.',
    'Earlier versions remain readable for comparison; this console does not expose a rollback or\napplication-rebinding operation.',
  ],
  [
    'content/docs/reference/errors.md',
    'Automatic retries of paid inference are never performed for you.',
    'Do not restart a committed or uncertain answer automatically. The gateway can use bounded eligible\nfallbacks before content is committed; that is distinct from replaying the same idempotency key.',
  ],
];
for (const [path, before, after] of edits) {
  const file = resolve(root, path);
  const content = readFileSync(file, 'utf8');
  if (content.includes(before)) writeFileSync(file, content.replace(before, after));
}

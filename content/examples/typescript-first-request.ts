import { HeimdallClient } from '@heimdall/sdk';

const client = new HeimdallClient({
  baseUrl: process.env.HEIMDALL_BASE_URL!,
  apiKey: process.env.HEIMDALL_API_KEY!,
});
const response = await client.invoke(
  {
    applicationProfile: 'coding-agent',
    policyRef: process.env.HEIMDALL_POLICY_REF!,
    messages: [{ role: 'user', content: [{ type: 'text', text: 'Explain this stack trace.' }] }],
  },
  { stream: false, idempotencyKey: crypto.randomUUID() },
);
if (!('ok' in response)) throw new Error('Expected an aggregated response.');
if (!response.ok) throw new Error(`${response.error.code}: ${response.error.message}`);

const result = response.value;
console.log(result.status, result.candidateId);
for (const event of result.events) {
  if (event.kind === 'text') process.stdout.write(event.delta);
}
if (result.status !== 'completed') {
  console.error('The response was interrupted. Check request activity before retrying.');
} else if (
  !result.events.some((event) => event.kind === 'finish' && event.reason === 'completed')
) {
  console.error(
    'The output is incomplete or truncated. Inspect the finish reason before continuing.',
  );
}

export interface ExampleRequest {
  prompt: string;
}

export function chatPayload(request: ExampleRequest) {
  return { model: 'auto', messages: [{ role: 'user', content: request.prompt }] };
}

/** POSIX/Git Bash quoting preserves apostrophes, command substitutions and newlines as data. */
export function chatCurl(request: ExampleRequest): string {
  const body = JSON.stringify(chatPayload(request), null, 2).replaceAll("'", "'\"'\"'");
  return `curl "$HEIMDALL_BASE_URL/v1/chat/completions" \\\n  -H "Authorization: Bearer $HEIMDALL_API_KEY" \\\n  -H "Content-Type: application/json" \\\n  -d '${body}'`;
}

/** The request in the official OpenAI clients. Credentials always come from the environment. */
export function sdkExamples(request: ExampleRequest, stream: boolean) {
  const prompt = JSON.stringify(request.prompt);
  const typescript = `import OpenAI from 'openai';

const client = new OpenAI({
  baseURL: \`\${process.env.HEIMDALL_BASE_URL}/v1\`,
  apiKey: process.env.HEIMDALL_API_KEY,
});
const reply = await client.chat.completions.create({
  model: 'auto',
  messages: [{ role: 'user', content: ${prompt} }],${stream ? '\n  stream: true,' : ''}
});
${
  stream
    ? "for await (const chunk of reply) process.stdout.write(chunk.choices[0]?.delta.content ?? '');"
    : 'console.log(reply.choices[0]?.message.content);'
}
`;
  const python = `import os

from openai import OpenAI

client = OpenAI(
    base_url=os.environ["HEIMDALL_BASE_URL"] + "/v1",
    api_key=os.environ["HEIMDALL_API_KEY"],
)
reply = client.chat.completions.create(
    model="auto",
    messages=[{"role": "user", "content": ${prompt}}],${stream ? '\n    stream=True,' : ''}
)
${
  stream
    ? `for chunk in reply:
    if chunk.choices:
        print(chunk.choices[0].delta.content or "", end="")`
    : 'print(reply.choices[0].message.content)'
}
`;
  return [
    { id: 'python', label: 'Python', language: 'python', code: python },
    { id: 'typescript', label: 'TypeScript', language: 'typescript', code: typescript },
  ];
}

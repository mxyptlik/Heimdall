import OpenAI from 'openai';

const client = new OpenAI({
  baseURL: `${process.env.HEIMDALL_BASE_URL}/v1`,
  apiKey: process.env.HEIMDALL_API_KEY,
});
const { data, response } = await client.chat.completions
  .create(
    { model: 'auto', messages: [{ role: 'user', content: 'Explain this stack trace.' }] },
    // Send the same key again only to retry this same request.
    { headers: { 'Idempotency-Key': crypto.randomUUID() } },
  )
  .withResponse();
console.log('Answered by', response.headers.get('heimdall-model'));
console.log(data.choices[0]?.message.content);

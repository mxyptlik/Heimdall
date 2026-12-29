'use client';

import { useId, useState } from 'react';
import { CopyButton } from '../copy-button';

const PLACE = 'YOUR-HEIMDALL-ADDRESS';
const KEY = 'YOUR-HEIMDALL-KEY';

type Tool = { name: string; where: string; code: (address: string, key: string) => string };

/** The settings that were tested; the same as in apps/api/README.md#connect-an-agent. */
export const TOOLS: Record<string, Tool> = {
  'claude-code': {
    name: 'Claude Code',
    where: 'Run these in your terminal, then start claude there. On Windows, use Git Bash.',
    code: (address, key) =>
      [
        `export ANTHROPIC_BASE_URL=${address}`,
        `export ANTHROPIC_AUTH_TOKEN=${key}`,
        'export ANTHROPIC_MODEL=auto',
        'export ANTHROPIC_DEFAULT_HAIKU_MODEL=auto:save',
        'claude',
      ].join('\n'),
  },
  codex: {
    name: 'Codex',
    where: 'Put this in ~/.codex/config.toml, and your key in the variable HEIMDALL_KEY.',
    code: (address) => `model = "auto"
model_provider = "heimdall"

[model_providers.heimdall]
name = "Heimdall"
base_url = "${address}/v1"
env_key = "HEIMDALL_KEY"
wire_api = "responses"`,
  },
  opencode: {
    name: 'OpenCode',
    where: 'Put this in opencode.json. It holds your key, so do not share the file.',
    code: (address, key) =>
      JSON.stringify(
        {
          model: 'heimdall/auto',
          small_model: 'heimdall/auto:save',
          provider: {
            heimdall: {
              npm: '@ai-sdk/openai-compatible',
              options: { baseURL: `${address}/v1`, apiKey: key },
              models: { auto: { tool_call: true }, 'auto:save': {} },
            },
          },
        },
        null,
        2,
      ),
  },
  python: {
    name: 'Python',
    where: 'First run: pip install openai',
    code: (address, key) => `from openai import OpenAI

client = OpenAI(base_url="${address}/v1", api_key="${key}")
reply = client.chat.completions.create(
    model="auto",
    messages=[{"role": "user", "content": "Say hello."}],
)
print(reply.choices[0].message.content)`,
  },
  typescript: {
    name: 'TypeScript',
    where: 'First run: npm install openai',
    code: (address, key) => `import OpenAI from 'openai';

const client = new OpenAI({ baseURL: '${address}/v1', apiKey: '${key}' });
const reply = await client.chat.completions.create({
  model: 'auto',
  messages: [{ role: 'user', content: 'Say hello.' }],
});
console.log(reply.choices[0]?.message.content);`,
  },
  other: {
    name: 'Something else',
    where: 'Any tool that lets you set a server address works. Give it these three things.',
    code: (address, key) => `Address: ${address}/v1\nKey:     ${key}\nModel:   auto`,
  },
};

/** Settings to copy for the tool someone uses, with their address and key already in place. */
export function Connect({ address, secret }: { address: string | null; secret?: string }) {
  const id = useId();
  const [chosen, setChosen] = useState('claude-code');
  const tool = TOOLS[chosen]!;
  const code = tool.code(address ?? PLACE, secret ?? KEY);
  return (
    <div className="grid gap-4">
      <div className="hd-field">
        <label htmlFor={id}>What are you connecting?</label>
        <select id={id} value={chosen} onChange={(event) => setChosen(event.target.value)}>
          {Object.entries(TOOLS).map(([value, each]) => (
            <option key={value} value={value}>
              {each.name}
            </option>
          ))}
        </select>
      </div>
      <p>{tool.where}</p>
      <pre className="hd-code" tabIndex={0} aria-label={`Settings for ${tool.name}`}>
        <code>{code}</code>
      </pre>
      <div>
        <CopyButton text={code} label="Copy" />
      </div>
      {address ? null : (
        <p className="hd-hint">
          Replace {PLACE} with the address of your Heimdall server. The person who runs it can tell
          you.
        </p>
      )}
      {secret ? null : (
        <p className="hd-hint">
          Replace {KEY} with a key from the API keys page. A key is shown only when it is made.
        </p>
      )}
    </div>
  );
}

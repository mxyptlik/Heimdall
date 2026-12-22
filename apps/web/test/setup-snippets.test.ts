// FE048: the integration snippets must describe the shipped SDK, not an
// imagined one. This test asserts the shapes the copy depends on, so a future
// rename in either SDK fails here instead of shipping a broken example.
import { describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..', '..', '..');

function read(relative: string): string {
  return readFileSync(join(ROOT, relative), 'utf8');
}

describe('integration setup snippets (FE048)', () => {
  it('names only contract fields that exist in the request schema', () => {
    const schema = read('packages/contracts/src/schemas/heimdall.v1.json');
    for (const field of ['applicationProfile', 'policyRef', 'messages']) {
      expect(schema, `route request field ${field}`).toContain(`"${field}"`);
    }
    expect(schema).toContain('"routeRequest"');
  });

  it('matches the Python client surface it documents', () => {
    const client = read('sdk/python/src/heimdall_sdk/client.py');
    // The documented call is a positional mapping plus an idempotency keyword.
    expect(client).toContain('def invoke(');
    expect(client).toContain('request: Optional[Mapping[str, Any]] = None');
    expect(client).toContain('idempotency_key');
    expect(client).toContain('class HeimdallClient');
    expect(client).toContain('class AsyncHeimdallClient');
    // The snippets read these constructor names.
    expect(client).toContain('base_url');
    expect(client).toContain('api_key');
  });

  it('unwraps the Python SDK result envelope in every public Python example', () => {
    for (const relative of [
      'content/examples/python-first-request.py',
      'content/examples/python-async-request.py',
    ]) {
      const page = read(relative);
      expect(page, relative).toContain('if not response.ok');
      expect(page, relative).toContain('response.value');
      expect(page, relative).not.toContain('print(result["status"])');
    }
    expect(read('apps/web/src/components/home-sections.tsx')).toContain(
      "loadExample('python-first-request.py')",
    );
    expect(read('apps/web/src/app/setup/page.tsx')).toContain('loadExample');
  });

  it('matches the TypeScript client surface it documents', () => {
    const client = read('sdk/typescript/src/client.ts');
    expect(client).toContain('export class HeimdallClient');
    expect(client).toContain('baseUrl');
    expect(client).toContain('apiKey');
    expect(client).toContain('export interface InvokeOptions');
    expect(client).toContain('idempotencyKey');
  });

  it('never embeds a literal secret or an internal hostname in the setup page', () => {
    const page = read('apps/web/src/app/setup/page.tsx');
    // Environment placeholders only.
    expect(read('content/examples/typescript-first-request.ts')).toContain(
      'process.env.HEIMDALL_API_KEY',
    );
    expect(read('content/examples/python-first-request.py')).toContain(
      'os.environ["HEIMDALL_API_KEY"]',
    );
    for (const name of [
      'python-first-request.py',
      'python-async-request.py',
      'typescript-first-request.ts',
    ]) {
      const snippet = read(`content/examples/${name}`);
      expect(snippet).not.toMatch(/hmk_[A-Za-z0-9]{6,}/);
      expect(snippet).not.toMatch(/127\.0\.0\.1|localhost/);
    }
    // No lookalike key, no private address.
    expect(page).not.toMatch(/hmk_[A-Za-z0-9]{6,}/);
    expect(page).not.toMatch(/127\.0\.0\.1/);
    expect(page).not.toMatch(/localhost/);
    // The install path is stated with the published package names. Those now live in
    // the single `site-links` module, so the page and the snippet cannot drift.
    const links = read('apps/web/src/lib/site-links.ts');
    expect(links).toContain('pip install heimdall-sdk');
    expect(links).toContain('npm install @heimdall/sdk');
    expect(page).toContain('SDK_INSTALL');
  });

  it('does not pin an arbitrary exact version in an install line', () => {
    const page = read('apps/web/src/app/setup/page.tsx');
    expect(page).not.toMatch(/@heimdall\/sdk@\d/);
    expect(page).not.toMatch(/pip install heimdall-sdk==\d/);
  });
});

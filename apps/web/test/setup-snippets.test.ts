// The setup examples use the official clients and carry no key or private address. That the Python
// ones really get an answer is tested in apps/api/tests/test_public_examples.py.
import { describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { SDK_INSTALL } from '@/lib/site-links';

const ROOT = join(import.meta.dirname, '..', '..', '..');
const read = (path: string) => readFileSync(join(ROOT, path), 'utf8');

describe('setup examples', () => {
  it.each(['python-first-request.py', 'python-async-request.py', 'typescript-first-request.ts'])(
    '%s takes its address and key from the environment',
    (name) => {
      const example = read(`content/examples/${name}`);
      expect(example).toContain('HEIMDALL_BASE_URL');
      expect(example).toContain('HEIMDALL_API_KEY');
      expect(example).toMatch(/model[=:] ?["']auto["']/);
      expect(example).not.toMatch(/hdk_|sk-|127\.0\.0\.1|localhost/);
    },
  );

  it('names the official packages, with no pinned version', () => {
    expect(SDK_INSTALL).toEqual({ python: 'pip install openai', typescript: 'npm install openai' });
    expect(read('apps/web/src/app/setup/page.tsx')).toContain('SDK_INSTALL');
  });
});

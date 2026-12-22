// Server-only, authored examples. No credential is read while building a page.
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

export function loadExample(
  name: 'python-first-request.py' | 'python-async-request.py' | 'typescript-first-request.ts',
) {
  return readFileSync(join(process.cwd(), '..', '..', 'content', 'examples', name), 'utf8').trim();
}

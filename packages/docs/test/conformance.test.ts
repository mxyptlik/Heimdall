// Every authored page is valid, its links lead somewhere, and none holds anything like a key.
import { describe, expect, it } from 'vitest';
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import {
  checkLinks,
  extractHeadings,
  parseFrontmatter,
  toFrontmatter,
  validateFrontmatter,
} from '../src/index.js';
import type { Doc } from '../src/pipeline.js';

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..', '..', '..');
const CONTENT = join(ROOT, 'content', 'docs');

function walk(dir: string, out: string[] = []): string[] {
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry);
    if (statSync(full).isDirectory()) walk(full, out);
    else if (entry.endsWith('.md')) out.push(full);
  }
  return out;
}

const FILES = walk(CONTENT);

const DOCS: Doc[] = FILES.map((file) => {
  const relative = file.replace(CONTENT, '').replace(/\\/g, '/').replace(/^\//, '');
  const parsed = parseFrontmatter(readFileSync(file, 'utf8'));
  const frontmatter = toFrontmatter(parsed.attributes, relative);
  return {
    ...frontmatter,
    file: relative,
    body: parsed.body,
    headings: extractHeadings(parsed.body),
  };
});

describe('documentation conformance (FE057)', () => {
  it('authored at least one public document', () => {
    expect(DOCS.length).toBeGreaterThan(3);
  });

  it('every document declares valid frontmatter', () => {
    const failures: string[] = [];
    for (const file of FILES) {
      const relative = file.replace(CONTENT, '').replace(/\\/g, '/').replace(/^\//, '');
      const parsed = parseFrontmatter(readFileSync(file, 'utf8'));
      failures.push(...validateFrontmatter(parsed.attributes, relative));
    }
    expect(failures).toEqual([]);
  });

  it('every internal link resolves to a document or an existing anchor', () => {
    expect(checkLinks(DOCS)).toEqual([]);
  });

  it('contains no secret-shaped value', () => {
    const offenders: string[] = [];
    for (const file of FILES) {
      const body = readFileSync(file, 'utf8');
      if (/h[dm]k_[A-Za-z0-9]{8,}/.test(body)) offenders.push(file);
      if (/sk-[A-Za-z0-9]{16,}/.test(body)) offenders.push(file);
      if (/-----BEGIN [A-Z ]*PRIVATE KEY-----/.test(body)) offenders.push(file);
    }
    expect(offenders).toEqual([]);
  });
});

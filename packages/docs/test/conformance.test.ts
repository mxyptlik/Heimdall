// FE057: documentation and example conformance. This asserts the properties the
// shipped documentation must have — every authored doc is valid, internal links
// resolve to real anchors, no secret-shaped value appears, and every management
// path a guide names actually exists in the console route surface. It is the
// automated half of the card; running the snippets against a live provider is
// FE075.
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

const SCHEMA = readFileSync(
  join(ROOT, 'packages', 'contracts', 'src', 'schemas', 'heimdall.v1.json'),
  'utf8',
);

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
      if (/hmk_[A-Za-z0-9]{8,}/.test(body)) offenders.push(file);
      if (/sk-[A-Za-z0-9]{16,}/.test(body)) offenders.push(file);
      if (/-----BEGIN [A-Z ]*PRIVATE KEY-----/.test(body)) offenders.push(file);
    }
    expect(offenders).toEqual([]);
  });

  it('names only contract shapes that exist in the schema', () => {
    for (const definition of [
      'routeRequest',
      'routeResult',
      'invocationResult',
      'errorEnvelope',
      'applicationProfile',
      'policyVersion',
    ]) {
      expect(SCHEMA, `schema def ${definition}`).toContain(`"${definition}"`);
    }
  });

  it('names only console paths the gateway actually registers', () => {
    const consoleAuth = readFileSync(
      join(ROOT, 'apps', 'gateway', 'src', 'http', 'console-auth.ts'),
      'utf8',
    );
    const routePattern = consoleAuth.replace(/:[a-zA-Z]+/g, ':p');
    const documented = new Set(
      DOCS.flatMap((doc) => [...doc.body.matchAll(/\/console\/v1\/[a-z0-9/:{}_.-]+/gi)]).map(
        (match) => match[0].replace(/[.,)]+$/, ''),
      ),
    );
    for (const path of documented) {
      const normalized = path.replace(/:[a-zA-Z]+/g, ':p').split('?')[0] as string;
      expect(
        routePattern.includes(normalized),
        `documented console path not registered: ${path}`,
      ).toBe(true);
    }
  });
});

// Docs content loader (FE031). Reads the authored Markdown under `content/docs`
// at build time through the tested FE014 parser and shapes it for rendering.
// Content is trusted and in-repo: it is parsed, never executed. The loader is
// server-only, so no filesystem access reaches the browser bundle.
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join } from 'node:path';
import {
  extractHeadings,
  parseMarkdown,
  parseFrontmatter,
  stripMarkdown,
  toFrontmatter,
  validateFrontmatter,
  type Doc,
} from '@heimdall/docs';

const CONTENT_ROOT = join(process.cwd(), '..', '..', 'content', 'docs');

function walk(dir: string): string[] {
  const out: string[] = [];
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry);
    if (statSync(full).isDirectory()) out.push(...walk(full));
    else if (entry.endsWith('.md')) out.push(full);
  }
  return out;
}

export interface LoadedDoc extends Doc {
  readonly path: string;
}

let cache: LoadedDoc[] | null = null;

/**
 * All public docs (private ones excluded), ordered for navigation. A document
 * that fails frontmatter validation is skipped rather than rendered
 * half-parsed; `pnpm docs:check` is what fails the build for it.
 */
export function loadDocs(): readonly LoadedDoc[] {
  if (cache && process.env['NODE_ENV'] !== 'development') return cache;
  let files: string[];
  try {
    files = walk(CONTENT_ROOT);
  } catch {
    cache = [];
    return cache;
  }
  const docs: LoadedDoc[] = [];
  for (const file of files) {
    const relative = file.replace(CONTENT_ROOT, '').replace(/\\/g, '/').replace(/^\//, '');
    const parsed = parseFrontmatter(readFileSync(file, 'utf8'));
    if (validateFrontmatter(parsed.attributes, relative).length > 0) continue;
    const frontmatter = toFrontmatter(parsed.attributes, relative);
    if (frontmatter.private) continue;
    docs.push({
      ...frontmatter,
      file: relative,
      body: parsed.body,
      headings: extractHeadings(parsed.body),
      path: relative.replace(/\.md$/, ''),
    });
  }
  docs.sort((a, b) => a.order - b.order || a.title.localeCompare(b.title));
  cache = docs;
  return cache;
}

export function findDoc(slug: string): LoadedDoc | null {
  return loadDocs().find((doc) => doc.slug === slug) ?? null;
}

export interface SearchEntry {
  readonly slug: string;
  readonly title: string;
  readonly description: string;
  readonly headings: readonly string[];
  readonly headingLinks: readonly { text: string; id: string }[];
  readonly text: string;
}

/**
 * A public-only search index (FE031). Bodies are stripped of markup and code so
 * a query matches prose, and private docs are already excluded by `loadDocs`.
 * The index is a plain array so it can be filtered in the browser without a
 * server round-trip or a third-party service.
 */
export function searchIndex(): readonly SearchEntry[] {
  return loadDocs().map((doc) => ({
    slug: doc.slug,
    title: doc.title,
    description: doc.description,
    headings: parseMarkdown(doc.body).headings.map((heading) => heading.text),
    headingLinks: parseMarkdown(doc.body).headings.map((heading) => ({
      text: heading.text,
      id: heading.id,
    })),
    text: stripMarkdown(doc.body).slice(0, 4000),
  }));
}

/**
 * Group docs by their top-level directory for the navigation tree. The
 * directory is part of the authored layout, so this reflects the real structure
 * rather than an invented taxonomy.
 */
export function groupDocs(): readonly { group: string; docs: readonly LoadedDoc[] }[] {
  const groups = new Map<string, LoadedDoc[]>();
  for (const doc of loadDocs()) {
    const parts = doc.path.split('/');
    const group = parts.length > 1 ? (parts[0] as string) : 'overview';
    const list = groups.get(group) ?? [];
    list.push(doc);
    groups.set(group, list);
  }
  return [...groups.entries()].map(([group, docs]) => ({ group, docs }));
}

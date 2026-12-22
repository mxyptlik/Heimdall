// Documentation pipeline (FE014): headings, link checking, search indexing and
// generated reference/llms/sitemap output. Pure functions so they are testable
// without touching the filesystem.
import type { DocFrontmatter } from './frontmatter.js';
import { headingSlug, parseMarkdown } from './markdown.js';

export interface Doc extends DocFrontmatter {
  /** Repo-relative source path, for error messages. */
  readonly file: string;
  readonly body: string;
  readonly headings: readonly string[];
}

export function slugifyHeading(text: string): string {
  return headingSlug(text);
}

export function extractHeadings(body: string): string[] {
  return parseMarkdown(body).headings.map((heading) => heading.id);
}

export function stripMarkdown(body: string): string {
  return parseMarkdown(body).text;
}

export function extractLinks(body: string): string[] {
  return parseMarkdown(body).links;
}

/** Broken internal links and missing anchors fail the build. */
export function checkLinks(docs: readonly Doc[]): string[] {
  const errors: string[] = [];
  const bySlug = new Map(docs.map((doc) => [doc.slug, doc]));
  for (const doc of docs) {
    for (const href of extractLinks(doc.body)) {
      if (/^(https?:|mailto:|tel:)/.test(href)) continue;
      if (href.startsWith('#')) {
        const anchor = href.slice(1);
        if (!doc.headings.includes(anchor)) {
          errors.push(`${doc.file}: missing anchor #${anchor}`);
        }
        continue;
      }
      if (href.startsWith('/docs/')) {
        const [pathPart, anchor] = href.slice('/docs/'.length).split('#');
        const slug = (pathPart ?? '').replace(/\/$/, '');
        if (slug === 'reference') {
          const anchors = ['machine', 'native-vs-compat', 'concepts', 'setup'];
          if (anchor && !anchors.includes(anchor))
            errors.push(`${doc.file}: link /docs/reference#${anchor} has no such heading`);
          continue;
        }
        const target = bySlug.get(slug);
        if (!target || (!doc.private && target.private)) {
          errors.push(`${doc.file}: broken link /docs/${slug}`);
        } else if (anchor && !target.headings.includes(anchor)) {
          errors.push(`${doc.file}: link /docs/${slug}#${anchor} has no such heading`);
        }
        continue;
      }
      if (href.startsWith('/')) continue; // other site routes are checked by the app shell
      errors.push(`${doc.file}: relative link '${href}' is not allowed in docs (use /docs/<slug>)`);
    }
  }
  return errors;
}

export interface SearchEntry {
  readonly slug: string;
  readonly title: string;
  readonly description: string;
  readonly tags: readonly string[];
  readonly headings: readonly string[];
  readonly excerpt: string;
}

export function buildSearchIndex(docs: readonly Doc[], revision: string) {
  const entries: SearchEntry[] = docs
    .filter((doc) => !doc.private)
    .sort((a, b) => a.order - b.order || a.title.localeCompare(b.title))
    .map((doc) => ({
      slug: doc.slug,
      title: doc.title,
      description: doc.description,
      tags: doc.tags,
      headings: doc.headings,
      excerpt: stripMarkdown(doc.body).slice(0, 240),
    }));
  return { schema: 'heimdall.docs.search.v1', revision, entries };
}

export function renderLlmsTxt(docs: readonly Doc[], siteUrl: string): string {
  const lines = [
    '# Heimdall documentation',
    '',
    '> Model-routing gateway for coding-agent, chat and RAG workloads. Tools are selected, never executed.',
    '',
    '## Guides',
  ];
  for (const doc of docs.filter((d) => !d.private).sort((a, b) => a.order - b.order)) {
    lines.push(`- [${doc.title}](${siteUrl}/docs/${doc.slug}): ${doc.description}`);
  }
  return `${lines.join('\n')}\n`;
}

export function renderSitemap(docs: readonly Doc[], siteUrl: string): string {
  const urls = docs
    .filter((doc) => !doc.private)
    .map(
      (doc) =>
        `  <url><loc>${siteUrl}/docs/${doc.slug}</loc><lastmod>${doc.updated}</lastmod></url>`,
    );
  return `<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n${urls.join('\n')}\n</urlset>\n`;
}

export interface ConsoleOperation {
  readonly operationId: string;
  readonly auth: string;
  readonly request?: string;
  readonly response: string;
  readonly errors: readonly string[];
}

export function renderApiReference(
  operations: Record<string, Record<string, ConsoleOperation>>,
): string {
  const lines = [
    '# API reference (generated)',
    '',
    'Generated from the contract operation maps. Do not edit by hand; run `pnpm --filter @heimdall/docs generate`.',
    '',
  ];
  for (const path of Object.keys(operations).sort()) {
    const methods = operations[path] as Record<string, ConsoleOperation>;
    lines.push(`## \`${path}\``, '');
    for (const method of Object.keys(methods).sort()) {
      const op = methods[method] as ConsoleOperation;
      lines.push(`### ${method.toUpperCase()} \`${op.operationId}\``, '');
      lines.push(`- **Auth:** ${op.auth}`);
      if (op.request) lines.push(`- **Request:** \`${op.request}\``);
      lines.push(`- **Response:** \`${op.response}\``);
      lines.push(`- **Errors:** ${op.errors.map((e) => `\`${e}\``).join(', ')}`, '');
    }
  }
  return `${lines.join('\n')}\n`;
}

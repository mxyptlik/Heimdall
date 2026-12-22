import { describe, expect, it } from 'vitest';
import {
  buildSearchIndex,
  checkLinks,
  extractHeadings,
  parseFrontmatter,
  renderApiReference,
  renderLlmsTxt,
  renderSitemap,
  slugifyHeading,
  toFrontmatter,
  validateFrontmatter,
  type Doc,
} from '../src/index.js';

function doc(partial: Partial<Doc> & Pick<Doc, 'slug' | 'body'>): Doc {
  return {
    title: partial.slug,
    description: 'A description long enough to pass validation.',
    tags: ['x'],
    version: 'v1',
    updated: '2026-09-25',
    order: 1,
    private: false,
    file: `${partial.slug}.md`,
    headings: extractHeadings(partial.body),
    ...partial,
  } as Doc;
}

describe('frontmatter', () => {
  it('parses a valid block and lists', () => {
    const raw = [
      '---',
      'title: Hello',
      'tags:',
      '  - a',
      '  - b',
      'private: true',
      '---',
      '# Body',
    ].join('\n');
    const parsed = parseFrontmatter(raw);
    expect(parsed.errors).toEqual([]);
    expect(parsed.attributes['title']).toBe('Hello');
    expect(parsed.attributes['tags']).toEqual(['a', 'b']);
    expect(parsed.attributes['private']).toBe(true);
    expect(parsed.body.trim()).toBe('# Body');
  });

  it('reports a missing block and invalid metadata', () => {
    expect(parseFrontmatter('# no frontmatter').errors).toContain('missing frontmatter block');
    const errors = validateFrontmatter({ slug: 'Bad Slug', updated: '25-09-2026' }, 'x.md');
    expect(errors.some((e) => e.includes("'title'"))).toBe(true);
    expect(errors.some((e) => e.includes("'slug'"))).toBe(true);
    expect(errors.some((e) => e.includes("'updated'"))).toBe(true);
  });

  it('converts attributes to typed frontmatter', () => {
    const fm = toFrontmatter(
      {
        title: 'T',
        description: 'D',
        slug: 's',
        tags: ['a'],
        version: 'v1',
        updated: '2026-01-01',
        order: '4',
      },
      'x.md',
    );
    expect(fm.order).toBe(4);
    expect(fm.private).toBe(false);
  });
});

describe('headings and links', () => {
  it('slugs headings and disambiguates duplicates', () => {
    expect(slugifyHeading('How a request is routed')).toBe('how-a-request-is-routed');
    const headings = extractHeadings('# One\n## Two\n## Two');
    expect(headings).toEqual(['one', 'two', 'two-1']);
  });

  it('ignores headings inside fenced code', () => {
    expect(extractHeadings('# Real\n```\n# Fake\n```')).toEqual(['real']);
  });

  it('flags broken, mis-anchored and relative links but allows external ones', () => {
    const target = doc({ slug: 'concepts/routing', body: '# Steps' });
    const good = doc({
      slug: 'a',
      body: 'See [routing](/docs/concepts/routing#steps) and [ext](https://example.com).',
    });
    expect(checkLinks([target, good])).toEqual([]);
    const broken = doc({ slug: 'b', body: '[x](/docs/does-not-exist)' });
    expect(checkLinks([target, broken])).toContain('b.md: broken link /docs/does-not-exist');
    const badAnchor = doc({ slug: 'c', body: '[x](/docs/concepts/routing#nope)' });
    expect(checkLinks([target, badAnchor])[0]).toContain('has no such heading');
    const relative = doc({ slug: 'd', body: '[x](./other.md)' });
    expect(checkLinks([relative])[0]).toContain('relative link');
  });
  it('allows the real API-reference page and rejects links from public prose to private content', () => {
    const page = doc({ slug: 'guide', body: '[API](/docs/reference#machine)' });
    expect(checkLinks([page])).toEqual([]);
    expect(checkLinks([doc({ slug: 'a', body: '[bad](/docs/reference#missing)' })])[0]).toContain(
      'no such heading',
    );
    const privatePage = doc({ slug: 'internal/notes', private: true, body: '# Notes' });
    expect(
      checkLinks([privatePage, doc({ slug: 'b', body: '[hidden](/docs/internal/notes)' })])[0],
    ).toContain('broken link');
  });
});

describe('generated output', () => {
  const publicDoc = doc({ slug: 'getting-started', body: '# Hi', order: 1 });
  const privateDoc = doc({ slug: 'internal/notes', body: '# Secret', order: 99, private: true });

  it('excludes private docs from search, llms.txt and sitemap', () => {
    const index = buildSearchIndex([publicDoc, privateDoc], 'r1');
    expect(index.entries.map((e) => e.slug)).toEqual(['getting-started']);
    const llms = renderLlmsTxt([publicDoc, privateDoc], 'https://x');
    expect(llms).toContain('/docs/getting-started');
    expect(llms).not.toContain('internal/notes');
    const sitemap = renderSitemap([publicDoc, privateDoc], 'https://x');
    expect(sitemap).not.toContain('internal/notes');
    expect(sitemap).toContain('<lastmod>2026-09-25</lastmod>');
  });

  it('renders an operation reference from the operation map', () => {
    const md = renderApiReference({
      '/console/v1/keys': {
        post: {
          operationId: 'createKey',
          auth: 'session+developer',
          request: 'apiKeyCreate',
          response: 'apiKeyIssued',
          errors: ['FORBIDDEN'],
        },
      },
    });
    expect(md).toContain('### POST `createKey`');
    expect(md).toContain('**Response:** `apiKeyIssued`');
    expect(md).toContain('`FORBIDDEN`');
  });
});

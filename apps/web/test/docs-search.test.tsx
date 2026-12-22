import { afterEach, describe, expect, it } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { DocsSearch, type SearchEntry } from '../src/components/docs-search';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';

afterEach(cleanup);
const index: SearchEntry[] = [
  {
    slug: 'concepts/routing',
    title: 'Routing',
    description: 'Policy enforcement and model selection.',
    headings: ['Hard gates', 'Hard gates'],
    headingLinks: [
      { text: 'Hard gates', id: 'hard-gates' },
      { text: 'Hard gates', id: 'hard-gates-2' },
    ],
    text: 'Policies constrain model ranking.',
  },
  {
    slug: 'concepts/policies',
    title: 'Policies',
    description: 'Choose floors and limits.',
    headings: ['Quality floors'],
    headingLinks: [{ text: 'Quality floors', id: 'quality-floors' }],
    text: 'Requirements your workspace can narrow.',
  },
];
function query(text: string) {
  fireEvent.change(screen.getByLabelText('Search the documentation'), { target: { value: text } });
}

describe('actual documentation search', () => {
  it('keeps results hidden for short input and ranks title hits first', () => {
    render(<DocsSearch index={index} />);
    query('p');
    expect(screen.queryAllByRole('link')).toHaveLength(0);
    query('policies');
    expect(screen.getAllByRole('link')[0]?.getAttribute('href')).toBe('/docs/concepts/policies');
  });
  it('matches readable heading text and uses the parser canonical anchor', () => {
    render(<DocsSearch index={index} />);
    query('HARD GATES');
    expect(screen.getByRole('link', { name: 'Routing' }).getAttribute('href')).toBe(
      '/docs/concepts/routing#hard-gates',
    );
  });
  it('shows recovery and does not emit a dangling hash without heading metadata', () => {
    render(<DocsSearch index={[{ ...index[0]!, headingLinks: [] }]} />);
    query('hard gates');
    expect(screen.getByRole('link', { name: 'Routing' }).getAttribute('href')).toBe(
      '/docs/concepts/routing',
    );
    query('no-match');
    expect(screen.getByRole('status').textContent).toContain('Try a broader term');
  });
});

describe('public content loader boundary', () => {
  const loader = readFileSync(
    join(dirname(fileURLToPath(import.meta.url)), '../src/lib/docs.ts'),
    'utf8',
  );
  it('filters private and invalid content before building the client index', () => {
    expect(loader).toContain('if (frontmatter.private) continue;');
    expect(loader).toContain(
      'validateFrontmatter(parsed.attributes, relative).length > 0) continue;',
    );
    expect(loader).toContain('stripMarkdown(doc.body)');
  });
});

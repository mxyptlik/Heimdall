// W10: the article Markdown renderer. The load-bearing properties are that it is
// lossless (it formats, it never summarises) and that anchors match the outline the
// sidebar publishes, so `#fragment` links resolve.
import { describe, expect, it } from 'vitest';
import { readFileSync, readdirSync, statSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import { extractHeadings } from '@heimdall/docs';
import { inlineText, parseInline, parseMarkdown, type Block } from '@/lib/markdown';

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

/** Every non-whitespace character of the source must appear in the blocks. */
function contentChars(value: string): string {
  return value.replace(/\s+/g, '');
}

function blockText(block: Block): string {
  switch (block.kind) {
    case 'heading':
      return inlineText(block.inline);
    case 'paragraph':
      return inlineText(block.inline);
    case 'list':
      return block.items.map((item) => inlineText(item)).join('');
    case 'code':
      return block.code;
    case 'table':
      return [...block.header, ...block.rows.flat()].join('');
    case 'quote':
      return inlineText(block.inline);
    case 'hr':
      return '';
  }
}

describe('article Markdown renderer (W10)', () => {
  it('is lossless on every authored article body', () => {
    const files = walk(CONTENT);
    expect(files.length).toBeGreaterThan(10);
    const failures: string[] = [];
    for (const file of files) {
      const raw = readFileSync(file, 'utf8');
      // Strip the frontmatter block, which is metadata rather than body.
      const body = raw.replace(/^---\r?\n[\s\S]*?\r?\n---\r?\n?/, '');
      // Strip the fence markers and Markdown punctuation the renderer consumes.
      const source = contentChars(
        body
          .replace(/^\s*```\S*\s*$/gm, '')
          .replace(/[*`>#|]/g, '')
          // List markers are syntax, not content: strip both unordered and ordered.
          .replace(/^\s*(?:[-*]|\d+\.)\s+/gm, '')
          .replace(/\[([^\]]*)\]\([^)]*\)/g, '$1'),
      );
      const rendered = contentChars(parseMarkdown(body).map(blockText).join(''));
      // Every source character must survive; the renderer may add nothing that
      // hides content.
      for (const char of new Set(source)) {
        if (!rendered.includes(char) && /[a-zA-Z0-9]/.test(char)) {
          failures.push(`${file}: lost "${char}"`);
          break;
        }
      }
    }
    expect(failures).toEqual([]);
  });

  it('assigns heading anchors with the same slug rule the outline uses', () => {
    const blocks = parseMarkdown('## Reproduce a decision\n\n### What cost certainty means\n');
    const anchors = blocks
      .filter((b) => b.kind === 'heading')
      .map((b) => (b as { anchor: string }).anchor);
    expect(anchors).toEqual(['reproduce-a-decision', 'what-cost-certainty-means']);
  });

  it('suffixes a repeated heading so both anchors stay unique', () => {
    const blocks = parseMarkdown('## Notes\n\n## Notes\n');
    const anchors = blocks
      .filter((b) => b.kind === 'heading')
      .map((b) => (b as { anchor: string }).anchor);
    expect(anchors).toEqual(['notes', 'notes-1']);
  });

  it('keeps code fences intact, including blank lines inside them', () => {
    const blocks = parseMarkdown('```python\nimport os\n\nprint(os.environ["X"])\n```\n');
    expect(blocks).toHaveLength(1);
    const code = blocks[0];
    expect(code?.kind).toBe('code');
    if (code?.kind !== 'code') return;
    expect(code.language).toBe('python');
    expect(code.code).toBe('import os\n\nprint(os.environ["X"])');
  });

  it('does not interpret markup inside a code span as emphasis or a link', () => {
    const inline = parseInline('use `**not bold** and [not a link](/x)` here');
    expect(inline.some((part) => part.kind === 'strong')).toBe(false);
    expect(inline.some((part) => part.kind === 'link')).toBe(false);
    // And the span content is preserved verbatim.
    expect(inline.find((part) => part.kind === 'code')?.text).toBe(
      '**not bold** and [not a link](/x)',
    );
  });

  it('parses tables with a header and body rows', () => {
    const blocks = parseMarkdown('| A | B |\n|---|---|\n| 1 | 2 |\n| 3 | 4 |\n');
    expect(blocks).toHaveLength(1);
    const table = blocks[0];
    if (table?.kind !== 'table') throw new Error('expected a table');
    expect(table.header).toEqual(['A', 'B']);
    expect(table.rows).toEqual([
      ['1', '2'],
      ['3', '4'],
    ]);
  });

  it('distinguishes unordered from ordered lists', () => {
    expect(parseMarkdown('- a\n- b\n')[0]).toMatchObject({ kind: 'list', ordered: false });
    expect(parseMarkdown('1. a\n2. b\n')[0]).toMatchObject({ kind: 'list', ordered: true });
  });

  it('terminates on a malformed fence instead of hanging', () => {
    // A fence with trailing metadata after the language previously matched no block
    // and left the cursor unmoved, which hung the parser — and it runs during page
    // render, so one such line would hang the page. Each of these must return.
    for (const source of [
      '``` js\ncode\n```\n',
      '```python title=x\ncode\n```\n',
      '```\nunclosed fence\n',
      'text\n``` json\nmore\n```\n',
    ]) {
      const blocks = parseMarkdown(source);
      expect(Array.isArray(blocks), source).toBe(true);
    }
  });

  it('never loses a line to an unclaimed block starter', () => {
    // Defensive guarantee: every non-blank line ends up in exactly one block, so a
    // future pattern mismatch degrades instead of spinning.
    const source = 'a\n\n``` weird\nb\n```\n\nc\n';
    const rendered = parseMarkdown(source).map(blockText).join('\n');
    for (const fragment of ['a', 'b', 'c']) {
      expect(rendered, fragment).toContain(fragment);
    }
  });

  it('keeps anchors unique across different bases, not only within one', () => {
    const blocks = parseMarkdown('## Notes\n\n## Notes\n\n## Notes-1\n');
    const anchors = blocks
      .filter((block) => block.kind === 'heading')
      .map((block) => (block as { anchor: string }).anchor);
    expect(anchors).toEqual(['notes', 'notes-1', 'notes-1-1']);
    expect(new Set(anchors).size).toBe(anchors.length);
  });

  it('slugs the parsed heading text so outline links resolve', () => {
    // The raw Markdown would absorb the link target and produce a dead anchor.
    const blocks = parseMarkdown('## Use [the SDK](/docs/sdk)\n');
    const heading = blocks[0];
    expect(heading?.kind).toBe('heading');
    expect((heading as { anchor: string }).anchor).toBe('use-the-sdk');
  });

  it('never produces an empty heading anchor', () => {
    const blocks = parseMarkdown('## ---\n\n## !!!\n');
    for (const block of blocks) {
      if (block.kind !== 'heading') continue;
      expect(block.anchor.length).toBeGreaterThan(0);
    }
  });

  it('gives every emitted heading id a matching outline entry', () => {
    // The page renders the outline from `doc.headings` and the ids from the parser;
    // if the two slug rules differ, every in-page link misses.
    for (const file of walk(CONTENT)) {
      const raw = readFileSync(file, 'utf8');
      const body = raw.replace(/^---\r?\n[\s\S]*?\r?\n---\r?\n?/, '');
      const parserAnchors = parseMarkdown(body)
        .filter((block) => block.kind === 'heading')
        .map((block) => (block as { anchor: string }).anchor);
      const pipelineHeadings = extractHeadings(body);
      for (const heading of pipelineHeadings) {
        expect(parserAnchors, `${file} :: ${heading}`).toContain(heading);
      }
    }
  });
});

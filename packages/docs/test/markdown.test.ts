import { describe, expect, it } from 'vitest';
import { parseMarkdown, extractHeadings, extractLinks, safeDocUrl } from '../src/index.js';

describe('one semantic Markdown AST', () => {
  it('indexes inline headings, Unicode, setext and colliding duplicates identically', () => {
    const body = '# **Café** 世界\n## Repeat\n## Repeat-1\n## Repeat\n\nSetext `title`\n---\n';
    const parsed = parseMarkdown(body);
    expect(parsed.headings.map((h) => h.id)).toEqual([
      'café-世界',
      'repeat',
      'repeat-1',
      'repeat-2',
      'setext-title',
    ]);
    expect(extractHeadings(body)).toEqual(parsed.headings.map((h) => h.id));
    expect(parsed.blocks.filter((b) => b.type === 'heading')).toHaveLength(5);
  });
  it('ignores code headings and links, and resolves reference links and GFM tables', () => {
    const body =
      '~~~md\n# Fake\n[x](javascript:bad)\n~~~\n\n[Guide][g]\n\n[g]: /docs/getting-started\n\n| Field | Meaning |\n| --- | --- |\n| `ok` | [Result](/docs/reference/errors) |';
    expect(extractHeadings(body)).toEqual([]);
    expect(extractLinks(body)).toEqual(['/docs/getting-started', '/docs/reference/errors']);
    expect(parseMarkdown(body).blocks.map((b) => b.type)).toEqual(['code', 'paragraph', 'table']);
  });
  it('renders raw HTML as text and refuses active or authority-changing links', () => {
    const parsed = parseMarkdown('<script>alert(1)</script>\n\n[x](javascript:alert%281%29)');
    expect(parsed.blocks[0]).toEqual({
      type: 'paragraph',
      children: [{ type: 'text', text: '<script>alert(1)</script>' }],
    });
    for (const url of [
      'javascript:alert(1)',
      'data:text/html,x',
      '//evil.example',
      '/\\evil.example',
      'https://user:pass@example.com',
      '/\n/evil',
    ])
      expect(safeDocUrl(url)).toBeNull();
    expect(safeDocUrl('/docs/guide#steps')).toBe('/docs/guide#steps');
    expect(safeDocUrl('https://example.com/guide')).toBe('https://example.com/guide');
  });
});

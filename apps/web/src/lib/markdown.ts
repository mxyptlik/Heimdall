/**
 * Article Markdown renderer (W10).
 *
 * The docs bodies are authored, trusted, in-repo Markdown. This is a deliberately
 * small parser for the subset the articles actually use, and it exists for one
 * reason the previous `<pre>` approach could not serve: fenced code must become a
 * real `CodeBlock` so a reader gets syntax colour and a copy button.
 *
 * Two properties are asserted by test:
 *
 * 1. **Lossless.** Every non-whitespace character of the source appears in the
 *    rendered blocks. The renderer formats; it does not summarise.
 * 2. **No HTML.** Nothing is ever parsed as markup. Inline emphasis, code and links
 *    become structured data, so a body containing `<script>` renders as text.
 */

export interface InlineText {
  readonly kind: 'text';
  readonly text: string;
}
export interface InlineCode {
  readonly kind: 'code';
  readonly text: string;
}
export interface InlineStrong {
  readonly kind: 'strong';
  readonly text: string;
}
export interface InlineLink {
  readonly kind: 'link';
  readonly text: string;
  readonly href: string;
}

export type Inline = InlineText | InlineCode | InlineStrong | InlineLink;

export type Block =
  | {
      readonly kind: 'heading';
      readonly level: number;
      readonly anchor: string;
      readonly inline: Inline[];
    }
  | { readonly kind: 'paragraph'; readonly inline: Inline[] }
  | { readonly kind: 'list'; readonly ordered: boolean; readonly items: readonly Inline[][] }
  | { readonly kind: 'code'; readonly language: string; readonly code: string }
  | {
      readonly kind: 'table';
      readonly header: readonly string[];
      readonly rows: readonly (readonly string[])[];
    }
  | { readonly kind: 'quote'; readonly inline: Inline[] }
  | { readonly kind: 'hr' };

/**
 * The slug rule used by the docs pipeline, reproduced here so the article outline,
 * the search index and the rendered heading ids cannot diverge. It is computed from
 * the *parsed* heading text, not the raw Markdown, so `## Use [the SDK](/docs/sdk)`
 * yields `use-the-sdk` rather than absorbing the link target.
 */
function slugify(text: string): string {
  return (
    text
      .normalize('NFKC')
      .toLowerCase()
      .replace(/[^\p{L}\p{N}\s-]/gu, '')
      .trim()
      .replace(/\s+/gu, '-') || 'section'
  );
}

/**
 * Inline parsing. Code spans are handled first so their contents are never
 * interpreted as emphasis or links, which is exactly the case that breaks naive
 * regex renderers.
 */
export function parseInline(source: string): Inline[] {
  const out: Inline[] = [];
  let buffer = '';
  let i = 0;

  const flush = () => {
    if (buffer.length > 0) {
      out.push({ kind: 'text', text: buffer });
      buffer = '';
    }
  };

  while (i < source.length) {
    const char = source[i] as string;

    if (char === '`') {
      const end = source.indexOf('`', i + 1);
      if (end !== -1) {
        flush();
        out.push({ kind: 'code', text: source.slice(i + 1, end) });
        i = end + 1;
        continue;
      }
    }

    if (char === '*' && source[i + 1] === '*') {
      const end = source.indexOf('**', i + 2);
      if (end !== -1) {
        flush();
        out.push({ kind: 'strong', text: source.slice(i + 2, end) });
        i = end + 2;
        continue;
      }
    }

    if (char === '[') {
      const close = source.indexOf(']', i + 1);
      if (close !== -1 && source[close + 1] === '(') {
        const hrefEnd = source.indexOf(')', close + 2);
        if (hrefEnd !== -1) {
          flush();
          out.push({
            kind: 'link',
            text: source.slice(i + 1, close),
            href: source.slice(close + 2, hrefEnd),
          });
          i = hrefEnd + 1;
          continue;
        }
      }
    }

    buffer += char;
    i += 1;
  }

  flush();
  return out;
}

/** Parse an authored body into blocks. */
export function parseMarkdown(body: string): Block[] {
  const lines = body.replace(/\r\n/g, '\n').split('\n');
  const blocks: Block[] = [];
  let i = 0;
  // Uniqueness is checked against every emitted id, not per base: `Notes`, `Notes`,
  // `Notes-1` must end `notes`, `notes-1`, `notes-1-1` rather than colliding on
  // `notes-1` and leaving the outline pointing at an id that does not exist.
  const emitted = new Set<string>();
  const seenBase = new Map<string, number>();

  const uniqueAnchor = (base: string): string => {
    let index = seenBase.get(base) ?? 0;
    let id = index === 0 ? base : `${base}-${index}`;
    while (emitted.has(id)) {
      index += 1;
      id = `${base}-${index}`;
    }
    seenBase.set(base, index + 1);
    emitted.add(id);
    return id;
  };

  while (i < lines.length) {
    const line = lines[i] as string;

    if (line.trim() === '') {
      i += 1;
      continue;
    }

    // Fenced code. Trailing metadata after the language is tolerated rather than
    // making the line a non-fence, which previously left `i` unmoved and hung.
    const fence = line.match(/^\s*```\s*(\S*)\s*.*$/);
    if (fence) {
      const language = (fence[1] ?? '').trim() || 'text';
      const collected: string[] = [];
      i += 1;
      while (i < lines.length && !/^\s*```\s*$/.test(lines[i] as string)) {
        collected.push(lines[i] as string);
        i += 1;
      }
      i += 1; // closing fence
      blocks.push({ kind: 'code', language, code: collected.join('\n') });
      continue;
    }

    const heading = line.match(/^(#{1,6})\s+(.*)$/);
    if (heading) {
      const level = (heading[1] as string).length;
      const inline = parseInline((heading[2] as string).trim());
      // Slug the parsed text, not the raw Markdown, so a heading containing a link
      // or emphasis produces the same anchor the outline publishes.
      blocks.push({
        kind: 'heading',
        level,
        anchor: uniqueAnchor(slugify(inlineText(inline))),
        inline,
      });
      i += 1;
      continue;
    }

    if (/^\s*(---|\*\*\*|___)\s*$/.test(line)) {
      blocks.push({ kind: 'hr' });
      i += 1;
      continue;
    }

    // Blockquote: consecutive `>` lines.
    if (/^\s*>/.test(line)) {
      const collected: string[] = [];
      while (i < lines.length && /^\s*>/.test(lines[i] as string)) {
        collected.push((lines[i] as string).replace(/^\s*>\s?/, ''));
        i += 1;
      }
      blocks.push({ kind: 'quote', inline: parseInline(collected.join(' ').trim()) });
      continue;
    }

    // Table: a header row followed by a separator row.
    if (line.includes('|') && /^\s*\|?[\s:|-]+\|[\s:|-]*$/.test(lines[i + 1] ?? '')) {
      const cells = (row: string): string[] =>
        row
          .replace(/^\s*\|/, '')
          .replace(/\|\s*$/, '')
          .split('|')
          .map((cell) => cell.trim());
      const header = cells(line);
      i += 2;
      const rows: string[][] = [];
      while (
        i < lines.length &&
        (lines[i] as string).includes('|') &&
        (lines[i] as string).trim() !== ''
      ) {
        rows.push(cells(lines[i] as string));
        i += 1;
      }
      blocks.push({ kind: 'table', header, rows });
      continue;
    }

    // Lists. A continuation line indented under an item joins that item.
    const listItem = line.match(/^\s*([-*]|\d+\.)\s+(.*)$/);
    if (listItem) {
      const ordered = /\d/.test(listItem[1] as string);
      const items: Inline[][] = [];
      while (i < lines.length) {
        const current = lines[i] as string;
        const match = current.match(/^\s*([-*]|\d+\.)\s+(.*)$/);
        if (!match) break;
        let text = match[2] as string;
        i += 1;
        while (i < lines.length && /^\s{2,}\S/.test(lines[i] as string)) {
          text += ` ${(lines[i] as string).trim()}`;
          i += 1;
        }
        items.push(parseInline(text.trim()));
      }
      blocks.push({ kind: 'list', ordered, items });
      continue;
    }

    // Paragraph: consume until a blank line or the start of another block.
    const paragraph: string[] = [];
    while (i < lines.length) {
      const current = lines[i] as string;
      if (
        current.trim() === '' ||
        /^\s*```/.test(current) ||
        /^#{1,6}\s/.test(current) ||
        /^\s*>/.test(current) ||
        /^\s*([-*]|\d+\.)\s+/.test(current) ||
        /^\s*(---|\*\*\*|___)\s*$/.test(current)
      ) {
        break;
      }
      paragraph.push(current.trim());
      i += 1;
    }
    if (paragraph.length > 0) {
      blocks.push({ kind: 'paragraph', inline: parseInline(paragraph.join(' ')) });
    } else {
      // Defensive: a block-starter the loops above did not claim must still consume
      // its line. Without this, any future pattern mismatch would spin forever
      // rather than degrade, and this parser runs during page render.
      blocks.push({ kind: 'paragraph', inline: parseInline(line.trim()) });
      i += 1;
    }
  }

  return blocks;
}

/** Plain text of an inline run, for headings and table cells. */
export function inlineText(inline: readonly Inline[]): string {
  return inline.map((part) => part.text).join('');
}

/**
 * The anchor the parser assigned to a leading H1 that repeats `title`.
 *
 * The article page renders its own `<h1>`, and `MarkdownContent` skips the
 * duplicate — but the skipped heading still consumed the source anchor, which is
 * what keeps a later heading of the same text at `-1`. Returning it lets the page
 * put that id on its own `<h1>` so a `#title-anchor` deep link still resolves, while
 * `parseMarkdown` remains the single source of anchor numbering.
 */
export function titleAnchorFor(body: string, title: string): string | undefined {
  const first = parseMarkdown(body)[0];
  if (first?.kind !== 'heading' || first.level !== 1) return undefined;
  return inlineText(first.inline).trim() === title.trim() ? first.anchor : undefined;
}

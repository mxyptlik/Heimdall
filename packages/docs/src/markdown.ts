import { Lexer, type Token, type Tokens } from 'marked';

export type InlineNode =
  | { readonly type: 'text' | 'code'; readonly text: string }
  | { readonly type: 'strong' | 'em' | 'del'; readonly children: readonly InlineNode[] }
  | {
      readonly type: 'link';
      readonly href: string | null;
      readonly children: readonly InlineNode[];
    }
  | { readonly type: 'image'; readonly src: string | null; readonly alt: string }
  | { readonly type: 'break' };

export type MarkdownBlock =
  | {
      readonly type: 'heading';
      readonly id: string;
      readonly depth: number;
      readonly text: string;
      readonly children: readonly InlineNode[];
    }
  | { readonly type: 'paragraph'; readonly children: readonly InlineNode[] }
  | { readonly type: 'code'; readonly code: string; readonly language: string }
  | { readonly type: 'quote'; readonly children: readonly MarkdownBlock[] }
  | {
      readonly type: 'list';
      readonly ordered: boolean;
      readonly start: number;
      readonly items: readonly {
        readonly checked: boolean | undefined;
        readonly children: readonly MarkdownBlock[];
      }[];
    }
  | {
      readonly type: 'table';
      readonly header: readonly (readonly InlineNode[])[];
      readonly rows: readonly (readonly (readonly InlineNode[])[])[];
      readonly align: readonly ('left' | 'center' | 'right' | null)[];
    }
  | { readonly type: 'rule' };

export interface MarkdownHeading {
  readonly id: string;
  readonly depth: number;
  readonly text: string;
}

/** Browser navigation URLs only; no active schemes or alternate authorities. */
export function safeDocUrl(value: string): string | null {
  const href = value.trim();
  if (!href || /[\u0000-\u0020\u007f\\]/u.test(href)) return null;
  if (href.startsWith('#')) return href;
  if (href.startsWith('/') && !href.startsWith('//')) return href;
  if (/^https?:\/\//i.test(href)) {
    try {
      const url = new URL(href);
      return url.username || url.password ? null : href;
    } catch {
      return null;
    }
  }
  if (/^mailto:[^?]+@[^?]+$/i.test(href)) return href;
  return null;
}

export function headingSlug(text: string): string {
  return (
    text
      .normalize('NFKC')
      .toLowerCase()
      .replace(/[^\p{L}\p{N}\s-]/gu, '')
      .trim()
      .replace(/\s+/gu, '-') || 'section'
  );
}

function inline(tokens: readonly Token[]): InlineNode[] {
  return tokens.flatMap((token): InlineNode[] => {
    switch (token.type) {
      case 'strong':
      case 'em':
      case 'del':
        return [{ type: token.type, children: inline((token as Tokens.Strong).tokens) }];
      case 'link': {
        const link = token as Tokens.Link;
        return [{ type: 'link', href: safeDocUrl(link.href), children: inline(link.tokens) }];
      }
      case 'image': {
        const image = token as Tokens.Image;
        return [{ type: 'image', src: safeDocUrl(image.href), alt: image.text }];
      }
      case 'codespan':
        return [{ type: 'code', text: (token as Tokens.Codespan).text }];
      case 'br':
        return [{ type: 'break' }];
      case 'escape':
        return [{ type: 'text', text: (token as Tokens.Escape).text }];
      case 'html':
        return [{ type: 'text', text: token.raw }];
      case 'text': {
        const text = token as Tokens.Text;
        return text.tokens ? inline(text.tokens) : [{ type: 'text', text: text.text }];
      }
      default:
        return [{ type: 'text', text: token.raw }];
    }
  });
}

function plain(nodes: readonly InlineNode[]): string {
  return nodes
    .map((node) =>
      'children' in node
        ? plain(node.children)
        : 'text' in node
          ? node.text
          : node.type === 'image'
            ? node.alt
            : ' ',
    )
    .join('');
}

/** One parse supplies rendered headings and every index. HTML is always escaped text. */
export function parseMarkdown(body: string) {
  const seen = new Map<string, number>();
  const headings: MarkdownHeading[] = [];
  const links: string[] = [];
  function block(tokens: readonly Token[]): MarkdownBlock[] {
    return tokens.flatMap((token): MarkdownBlock[] => {
      switch (token.type) {
        case 'space':
        case 'def':
          return [];
        case 'heading': {
          const heading = token as Tokens.Heading;
          const children = inline(heading.tokens);
          const text = plain(children);
          const base = headingSlug(text);
          let index = seen.get(base) ?? 0;
          let id = index ? `${base}-${index}` : base;
          while (headings.some((existing) => existing.id === id)) {
            index++;
            id = `${base}-${index}`;
          }
          seen.set(base, index + 1);
          headings.push({ id, depth: heading.depth, text });
          return [{ type: 'heading', id, depth: heading.depth, text, children }];
        }
        case 'paragraph':
        case 'text': {
          const paragraph = token as Tokens.Paragraph;
          return [
            {
              type: 'paragraph',
              children: paragraph.tokens
                ? inline(paragraph.tokens)
                : [{ type: 'text', text: paragraph.text }],
            },
          ];
        }
        case 'code': {
          const code = token as Tokens.Code;
          return [{ type: 'code', code: code.text, language: code.lang?.split(/\s/)[0] ?? 'text' }];
        }
        case 'blockquote':
          return [{ type: 'quote', children: block((token as Tokens.Blockquote).tokens) }];
        case 'list': {
          const list = token as Tokens.List;
          return [
            {
              type: 'list',
              ordered: list.ordered,
              start: typeof list.start === 'number' ? list.start : 1,
              items: list.items.map((item) => ({
                checked: item.checked,
                children: block(item.tokens),
              })),
            },
          ];
        }
        case 'table': {
          const table = token as Tokens.Table;
          return [
            {
              type: 'table',
              header: table.header.map((cell) => inline(cell.tokens)),
              rows: table.rows.map((row) => row.map((cell) => inline(cell.tokens))),
              align: table.align,
            },
          ];
        }
        case 'hr':
          return [{ type: 'rule' }];
        case 'html':
          return [{ type: 'paragraph', children: [{ type: 'text', text: token.raw }] }];
        default:
          return [{ type: 'paragraph', children: [{ type: 'text', text: token.raw }] }];
      }
    });
  }
  const tokens = Lexer.lex(body, { gfm: true });
  const blocks = block(tokens);
  function collect(nodes: readonly Token[]) {
    for (const token of nodes) {
      if (token.type === 'link') links.push((token as Tokens.Link).href);
      if (token.type === 'list')
        for (const item of (token as Tokens.List).items) collect(item.tokens);
      else if (token.type === 'table')
        for (const cell of [
          ...(token as Tokens.Table).header,
          ...(token as Tokens.Table).rows.flat(),
        ])
          collect(cell.tokens);
      else if ('tokens' in token && Array.isArray(token.tokens)) collect(token.tokens);
    }
  }
  collect(tokens);
  const textOfBlocks = (nodes: readonly MarkdownBlock[]): string =>
    nodes
      .map((node): string => {
        if (node.type === 'code' || node.type === 'rule') return '';
        if (node.type === 'quote') return textOfBlocks(node.children);
        if (node.type === 'list')
          return node.items.map((item) => textOfBlocks(item.children)).join(' ');
        if (node.type === 'table')
          return [...node.header, ...node.rows.flat()].map(plain).join(' ');
        return plain(node.children);
      })
      .join(' ');
  return { blocks, headings, links, text: textOfBlocks(blocks).replace(/\s+/g, ' ').trim() };
}

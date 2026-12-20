import Link from 'next/link';
import { CodeBlock } from './code-block';
import { inlineText, parseMarkdown, type Block, type Inline } from '@/lib/markdown';

/**
 * Renders an authored article body (W10).
 *
 * A server component: parsing happens on the server and only the resulting
 * elements reach the client, except for the code blocks, which are the interactive
 * part.
 *
 * Three behaviours are deliberate and tested:
 *
 * 1. **No HTML is interpreted.** Inline syntax becomes structured elements and every
 *    text run is escaped by React, so a body containing `<script>` renders as text.
 * 2. **A dangerous link scheme is dropped.** A `javascript:` or `data:` target is
 *    rendered as plain text rather than an anchor, so an authored mistake cannot
 *    become an XSS vector.
 * 3. **No duplicate title.** When the caller supplies `title`, a leading `#`
 *    heading that merely repeats it is skipped, because the page already renders it.
 */

/** Schemes an authored link may use. Anything else is not turned into an anchor. */
const SAFE_SCHEME = /^(https?:|mailto:|\/|#)/i;

export function MarkdownContent({ body, title }: { body: string; title?: string }) {
  const parsed = parseMarkdown(body);
  // Drop a leading H1 that repeats the page title the caller already renders.
  const blocks =
    title !== undefined &&
    parsed[0]?.kind === 'heading' &&
    parsed[0].level === 1 &&
    inlineText(parsed[0].inline).trim() === title.trim()
      ? parsed.slice(1)
      : parsed;

  return (
    <div className="heimdall-prose">
      {blocks.map((block, index) => (
        <BlockView key={index} block={block} />
      ))}
    </div>
  );
}

function BlockView({ block }: { block: Block }) {
  switch (block.kind) {
    case 'heading': {
      const text = inlineText(block.inline);
      const anchor = block.anchor;
      const content = (
        <a className="no-underline hover:text-accent" href={`#${anchor}`}>
          {text}
        </a>
      );
      if (block.level <= 1) {
        return (
          <h1 id={anchor} className="mb-4 mt-0 scroll-mt-24">
            {content}
          </h1>
        );
      }
      if (block.level === 2) {
        return (
          <h2 id={anchor} className="mb-3 mt-10 scroll-mt-24 font-bold">
            {content}
          </h2>
        );
      }
      return (
        <h3 id={anchor} className="mb-2 mt-8 scroll-mt-24">
          {content}
        </h3>
      );
    }
    case 'paragraph':
      return (
        <p className="my-4 max-w-[72ch]">
          <InlineRun inline={block.inline} />
        </p>
      );
    case 'list':
      return block.ordered ? (
        <ol className="my-4 list-decimal space-y-2 pl-6">
          {block.items.map((item, index) => (
            <li key={index}>
              <InlineRun inline={item} />
            </li>
          ))}
        </ol>
      ) : (
        <ul className="my-4 list-disc space-y-2 pl-6">
          {block.items.map((item, index) => (
            <li key={index}>
              <InlineRun inline={item} />
            </li>
          ))}
        </ul>
      );
    case 'code':
      return <CodeBlock language={block.language} code={block.code} />;
    case 'table':
      return (
        <div className="my-6 overflow-x-auto">
          <table aria-label="Reference table" className="w-full border-collapse text-sm">
            <thead>
              <tr>
                {block.header.map((cell, index) => (
                  <th key={index} scope="col" className="border-b border-border pb-2 text-left">
                    {cell}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {block.rows.map((row, rowIndex) => (
                <tr key={rowIndex}>
                  {row.map((cell, cellIndex) => (
                    <td key={cellIndex} className="border-b border-border px-3 py-2 align-top">
                      {cell}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );
    case 'quote':
      return (
        <blockquote className="my-6 border-l-4 border-accent pl-4 text-muted">
          <InlineRun inline={block.inline} />
        </blockquote>
      );
    case 'hr':
      return <hr className="my-10 border-border" />;
    default:
      return null;
  }
}

function InlineRun({ inline }: { inline: readonly Inline[] }) {
  return (
    <>
      {inline.map((part, index) => {
        switch (part.kind) {
          case 'code':
            return (
              <code key={index} className="rounded-sm bg-surface-sunken px-1.5 py-0.5 text-[0.9em]">
                {part.text}
              </code>
            );
          case 'strong':
            return <strong key={index}>{part.text}</strong>;
          case 'link': {
            // An unsafe scheme degrades to its text rather than becoming an anchor.
            if (!SAFE_SCHEME.test(part.href.trim())) {
              return <span key={index}>{part.text}</span>;
            }
            // An in-repo link is routed; anything else is a plain anchor, so a
            // relative path cannot be handed to next/link by mistake.
            if (part.href.startsWith('/')) {
              return (
                <Link key={index} href={part.href}>
                  {part.text}
                </Link>
              );
            }
            return (
              <a key={index} href={part.href} rel="noreferrer">
                {part.text}
              </a>
            );
          }
          default:
            return <span key={index}>{part.text}</span>;
        }
      })}
    </>
  );
}

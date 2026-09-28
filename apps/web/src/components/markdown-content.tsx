import { createElement, Fragment, type ReactNode } from 'react';
import { parseMarkdown, type InlineNode, type MarkdownBlock } from '@heimdall/docs';
import { CodeBlock } from './code-block';

function inline(nodes: readonly InlineNode[]): ReactNode {
  return nodes.map((node, index) => {
    switch (node.type) {
      case 'text':
        return <Fragment key={index}>{node.text}</Fragment>;
      case 'code':
        return <code key={index}>{node.text}</code>;
      case 'strong':
        return <strong key={index}>{inline(node.children)}</strong>;
      case 'em':
        return <em key={index}>{inline(node.children)}</em>;
      case 'del':
        return <del key={index}>{inline(node.children)}</del>;
      case 'link':
        return node.href ? (
          <a
            key={index}
            href={node.href}
            rel={/^https?:/.test(node.href) ? 'noreferrer' : undefined}
          >
            {inline(node.children)}
          </a>
        ) : (
          <Fragment key={index}>{inline(node.children)}</Fragment>
        );
      case 'image':
        return node.src?.startsWith('/') ? (
          <img key={index} src={node.src} alt={node.alt} loading="lazy" />
        ) : node.src ? (
          <a key={index} href={node.src}>
            {node.alt || 'View illustration'}
          </a>
        ) : (
          <Fragment key={index}>{node.alt}</Fragment>
        );
      case 'break':
        return <br key={index} />;
    }
  });
}

function blocks(nodes: readonly MarkdownBlock[]): ReactNode {
  return nodes.map((node, index) => {
    switch (node.type) {
      case 'heading':
        return createElement(
          `h${Math.min(Math.max(node.depth, 2), 6)}`,
          { id: node.id, key: index },
          <a className="heimdall-heading-anchor" href={`#${node.id}`}>
            {inline(node.children)}
          </a>,
        );
      case 'paragraph':
        return <p key={index}>{inline(node.children)}</p>;
      case 'code':
        return <CodeBlock key={index} code={node.code} language={node.language} />;
      case 'quote':
        return <blockquote key={index}>{blocks(node.children)}</blockquote>;
      case 'rule':
        return <hr key={index} />;
      case 'list':
        return createElement(
          node.ordered ? 'ol' : 'ul',
          { key: index, ...(node.ordered ? { start: node.start } : {}) },
          node.items.map((item, itemIndex) => (
            <li key={itemIndex}>
              {item.checked !== undefined ? (
                <span className="heimdall-task-status">
                  {item.checked ? 'Completed: ' : 'To do: '}
                </span>
              ) : null}
              {blocks(item.children)}
            </li>
          )),
        );
      case 'table':
        return (
          <div
            key={index}
            className="heimdall-table-scroll"
            tabIndex={0}
            role="region"
            aria-label="Reference table"
          >
            <table aria-label="Reference table">
              <thead>
                <tr>
                  {node.header.map((cell, cellIndex) => (
                    <th
                      scope="col"
                      key={cellIndex}
                      style={{ textAlign: node.align[cellIndex] ?? undefined }}
                    >
                      {inline(cell)}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {node.rows.map((row, rowIndex) => (
                  <tr key={rowIndex}>
                    {row.map((cell, cellIndex) => (
                      <td key={cellIndex} style={{ textAlign: node.align[cellIndex] ?? undefined }}>
                        {inline(cell)}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        );
    }
  });
}

/** No raw HTML or executable Markdown reaches React. IDs share the index parser. */
export function MarkdownContent({ body, title }: { body: string; title?: string }) {
  const parsed = parseMarkdown(body).blocks;
  const first = parsed[0];
  const content =
    first?.type === 'heading' && first.depth === 1 && first.text === title
      ? parsed.slice(1)
      : parsed;
  return <div className="heimdall-doc-body heimdall-prose">{blocks(content)}</div>;
}

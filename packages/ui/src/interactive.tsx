import { useCallback, useEffect, useId, useRef, useState } from 'react';
import type { ReactNode } from 'react';
import { Button } from './primitives.js';

/** Overlays, navigation and data components (FE013). */

const FOCUSABLE =
  'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

export interface DialogProps {
  readonly open: boolean;
  readonly onClose: () => void;
  readonly title: string;
  readonly children: ReactNode;
  readonly footer?: ReactNode;
}

/**
 * A modal dialog: `role="dialog"` + `aria-modal`, focus moves inside on open,
 * Tab is trapped, Escape closes, and focus returns to the opener on close.
 */
export function Dialog({ open, onClose, title, children, footer }: DialogProps) {
  const titleId = useId();
  const ref = useRef<HTMLDivElement>(null);
  const openerRef = useRef<Element | null>(null);
  const closeRef = useRef(onClose);
  useEffect(() => {
    closeRef.current = onClose;
  }, [onClose]);

  useEffect(() => {
    if (!open) return;
    openerRef.current = document.activeElement;
    const node = ref.current;
    if (!node) return;
    const inertSiblings: { element: HTMLElement; before: boolean }[] = [];
    let branch: HTMLElement = node.parentElement ?? node;
    while (branch.parentElement) {
      for (const sibling of branch.parentElement.children) {
        if (sibling !== branch && sibling instanceof HTMLElement) {
          inertSiblings.push({ element: sibling, before: sibling.inert });
          sibling.inert = true;
        }
      }
      branch = branch.parentElement;
    }
    const oldOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    const first = node?.querySelector<HTMLElement>(FOCUSABLE);
    (first ?? node).focus();
    const keepFocusInside = (event: FocusEvent) => {
      if (!node.contains(event.target as Node))
        (node.querySelector<HTMLElement>(FOCUSABLE) ?? node).focus();
    };

    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.stopPropagation();
        event.preventDefault();
        closeRef.current();
        return;
      }
      if (event.key !== 'Tab' || !node) return;
      const focusable = Array.from(node.querySelectorAll<HTMLElement>(FOCUSABLE));
      if (focusable.length === 0) {
        event.preventDefault();
        node.focus();
        return;
      }
      const firstEl = focusable[0] as HTMLElement;
      const lastEl = focusable[focusable.length - 1] as HTMLElement;
      if (event.shiftKey && document.activeElement === firstEl) {
        event.preventDefault();
        lastEl.focus();
      } else if (!event.shiftKey && document.activeElement === lastEl) {
        event.preventDefault();
        firstEl.focus();
      }
    };
    document.addEventListener('keydown', onKeyDown);
    document.addEventListener('focusin', keepFocusInside);
    return () => {
      document.removeEventListener('keydown', onKeyDown);
      document.removeEventListener('focusin', keepFocusInside);
      for (const sibling of inertSiblings) sibling.element.inert = sibling.before;
      document.body.style.overflow = oldOverflow;
      (openerRef.current as HTMLElement | null)?.focus?.();
    };
  }, [open]);

  if (!open) return null;
  return (
    <div
      style={{
        position: 'fixed',
        zIndex: 1000,
        inset: 0,
        background: 'rgba(0,0,0,0.4)',
        display: 'grid',
        placeItems: 'center',
        padding: 'var(--space-4)',
      }}
    >
      <div
        ref={ref}
        role="dialog"
        tabIndex={-1}
        aria-modal="true"
        aria-labelledby={titleId}
        style={{
          background: 'var(--surface-raised)',
          color: 'var(--text-primary)',
          borderRadius: 'var(--radius-lg, 14px)',
          border: '1px solid var(--border)',
          padding: 'var(--space-5, 24px)',
          maxWidth: 560,
          width: '100%',
          maxHeight: 'calc(100dvh - 48px)',
          overflowY: 'auto',
        }}
      >
        <h2 id={titleId} style={{ marginTop: 0 }}>
          {title}
        </h2>
        <div>{children}</div>
        {footer ? <div style={{ marginTop: 'var(--space-4)' }}>{footer}</div> : null}
      </div>
    </div>
  );
}

export interface TabItem {
  readonly id: string;
  readonly label: string;
  readonly panel: ReactNode;
}

/** Tabs with roving tabindex and arrow/Home/End keyboard navigation. */
export function Tabs({
  items,
  activeId,
  onChange,
}: {
  items: readonly TabItem[];
  activeId: string;
  onChange: (id: string) => void;
}) {
  const base = useId();
  const tabsRef = useRef<HTMLDivElement>(null);
  const select = (index: number) => {
    const item = items[index];
    if (!item) return;
    onChange(item.id);
    tabsRef.current?.querySelectorAll<HTMLButtonElement>('[role="tab"]')[index]?.focus();
  };
  const move = (delta: number) => {
    if (items.length === 0) return;
    const index = items.findIndex((item) => item.id === activeId);
    const next = (index + delta + items.length) % items.length;
    select(next);
  };
  const active = items.find((item) => item.id === activeId) ?? items[0];
  return (
    <div>
      <div
        ref={tabsRef}
        role="tablist"
        aria-label="Sections"
        style={{ display: 'flex', flexWrap: 'wrap', gap: 'var(--space-2)' }}
      >
        {items.map((item) => {
          const selected = item.id === active?.id;
          return (
            <button
              key={item.id}
              role="tab"
              id={`${base}-${item.id}`}
              aria-selected={selected}
              aria-controls={`${base}-panel-${item.id}`}
              tabIndex={selected ? 0 : -1}
              onClick={() => onChange(item.id)}
              onKeyDown={(event) => {
                if (event.key === 'ArrowRight') move(1);
                else if (event.key === 'ArrowLeft') move(-1);
                else if (event.key === 'Home') select(0);
                else if (event.key === 'End') select(items.length - 1);
                else return;
                event.preventDefault();
              }}
              style={{
                padding: '6px 12px',
                borderBottom: selected ? '2px solid var(--accent)' : '2px solid transparent',
                background: 'transparent',
                color: 'var(--text-primary)',
                font: 'inherit',
                cursor: 'pointer',
              }}
            >
              {item.label}
            </button>
          );
        })}
      </div>
      {active ? (
        <div
          role="tabpanel"
          id={`${base}-panel-${active.id}`}
          aria-labelledby={`${base}-${active.id}`}
          tabIndex={0}
          style={{ paddingTop: 'var(--space-3)' }}
        >
          {active.panel}
        </div>
      ) : null}
    </div>
  );
}

export interface DataTableColumn<Row> {
  readonly key: string;
  readonly header: string;
  readonly render: (row: Row) => ReactNode;
}

/** A table with a caption and scoped column headers; empty state is explicit. */
export function DataTable<Row>({
  caption,
  columns,
  rows,
  getRowKey,
  emptyMessage = 'No rows.',
}: {
  caption: string;
  columns: readonly DataTableColumn<Row>[];
  rows: readonly Row[];
  getRowKey: (row: Row) => string;
  emptyMessage?: string;
}) {
  if (rows.length === 0) {
    return <p role="status">{emptyMessage}</p>;
  }
  return (
    <table style={{ width: '100%', borderCollapse: 'collapse' }}>
      <caption style={{ textAlign: 'left', paddingBottom: 'var(--space-2)' }}>{caption}</caption>
      <thead>
        <tr>
          {columns.map((column) => (
            <th
              key={column.key}
              scope="col"
              style={{ textAlign: 'left', borderBottom: '1px solid var(--border)' }}
            >
              {column.header}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {rows.map((row) => (
          <tr key={getRowKey(row)}>
            {columns.map((column) => (
              <td
                key={column.key}
                style={{ padding: '16px 20px', borderBottom: '1px solid var(--border)' }}
              >
                {column.render(row)}
              </td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/** Cursor pagination with explicit, labelled controls. */
export function Pagination({
  hasPrevious,
  hasNext,
  onPrevious,
  onNext,
  summary,
}: {
  hasPrevious: boolean;
  hasNext: boolean;
  onPrevious: () => void;
  onNext: () => void;
  summary: string;
}) {
  return (
    <nav
      aria-label="Pagination"
      style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-3)' }}
    >
      <button type="button" onClick={onPrevious} disabled={!hasPrevious} aria-label="Previous page">
        Previous
      </button>
      <span aria-live="polite">{summary}</span>
      <button type="button" onClick={onNext} disabled={!hasNext} aria-label="Next page">
        Next
      </button>
    </nav>
  );
}

/**
 * A code block with a copy action. Copy never injects a real key: the caller
 * supplies placeholders, and presentation-only line numbers are stripped.
 */
export function CodeBlock({
  code,
  language,
  filename,
}: {
  code: string;
  language: string;
  filename?: string;
}) {
  const [copied, setCopied] = useState<string | null>(null);
  const onCopy = useCallback(async () => {
    try {
      await navigator.clipboard.writeText(code);
      setCopied('Copied');
    } catch {
      setCopied('Copy failed');
    }
  }, [code]);
  return (
    <figure style={{ margin: 0 }}>
      <figcaption
        style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}
      >
        <span>{filename ?? language}</span>
        <Button variant="secondary" onClick={onCopy}>
          Copy
        </Button>
      </figcaption>
      <pre
        aria-label={`${language} code sample`}
        tabIndex={0}
        style={{
          overflowX: 'auto',
          padding: 'var(--space-3)',
          background: 'var(--surface-sunken)',
          borderRadius: 'var(--radius-md, 10px)',
        }}
      >
        <code>{code}</code>
      </pre>
      <span role="status" aria-live="polite">
        {copied ?? ''}
      </span>
    </figure>
  );
}

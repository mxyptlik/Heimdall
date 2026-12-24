import { useCallback, useEffect, useId, useRef, useState } from 'react';
import type { ReactNode } from 'react';
import { Button } from './primitives.js';

/**
 * Overlays, navigation and data components (FE013; Tailwind migration W05).
 *
 * Only the styling mechanism changed. The focus trap, `inert` sibling handling,
 * Escape/Tab behaviour, roving tabindex and arrow/Home/End navigation are byte-for-
 * byte the same logic as before, because those are the accessible behaviours the
 * migration must not regress.
 */

const FOCUSABLE =
  'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

export interface DialogProps {
  readonly open: boolean;
  readonly onClose: () => void;
  readonly title: string;
  readonly children: ReactNode;
  readonly footer?: ReactNode;
  /** False when something would be lost, such as a key shown once. The content must then offer the way out. */
  readonly closable?: boolean;
}

/**
 * A modal dialog: `role="dialog"` + `aria-modal`, focus moves inside on open,
 * Tab is trapped, Escape or a click outside closes, and focus returns to the opener on close.
 * Focus starts on `[data-autofocus]`, or else on the first control of the content.
 */
export function Dialog({ open, onClose, title, children, footer, closable = true }: DialogProps) {
  const titleId = useId();
  const ref = useRef<HTMLDivElement>(null);
  const openerRef = useRef<Element | null>(null);
  const bodyRef = useRef<HTMLDivElement>(null);
  const closeRef = useRef(onClose);
  useEffect(() => {
    closeRef.current = closable ? onClose : () => undefined;
  }, [onClose, closable]);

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
    const first =
      node.querySelector<HTMLElement>('[data-autofocus]') ??
      bodyRef.current?.querySelector<HTMLElement>(FOCUSABLE) ??
      node.querySelector<HTMLElement>(FOCUSABLE);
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
      // The opener may be gone, for example when its row was removed.
      const opener = openerRef.current as HTMLElement | null;
      if (opener?.isConnected) opener.focus?.();
      else document.querySelector<HTMLElement>('main')?.focus();
    };
  }, [open]);

  if (!open) return null;
  return (
    <div
      className="heimdall-dialog-backdrop fixed inset-0 z-[1000] grid place-items-center bg-black/50 p-4 max-[640px]:place-items-end max-[640px]:p-0"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) closeRef.current();
      }}
    >
      <div
        ref={ref}
        role="dialog"
        tabIndex={-1}
        aria-modal="true"
        aria-labelledby={titleId}
        className="w-full max-w-[560px] max-h-[calc(100dvh-48px)] overflow-y-auto rounded-lg border border-border bg-surface-raised p-6 text-ink shadow-xl max-[640px]:max-w-none max-[640px]:rounded-b-none max-[640px]:p-5"
      >
        <div className="mb-4 flex items-start justify-between gap-4">
          <h2 id={titleId} className="m-0 text-xl">
            {title}
          </h2>
          {closable ? (
            <button
              type="button"
              aria-label="Close this window"
              onClick={() => closeRef.current()}
              className="-mr-2 -mt-1 grid size-9 shrink-0 cursor-pointer place-items-center rounded-md border-0 bg-transparent text-xl text-muted hover:bg-surface-sunken hover:text-ink"
            >
              <span aria-hidden="true">×</span>
            </button>
          ) : null}
        </div>
        <div ref={bodyRef}>{children}</div>
        {footer ? <div className="mt-4">{footer}</div> : null}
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
      <div ref={tabsRef} role="tablist" aria-label="Sections" className="flex flex-wrap gap-2">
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
              className={`cursor-pointer border-b-2 bg-transparent px-3 py-1.5 text-ink font-[inherit] ${
                selected ? 'border-accent' : 'border-transparent'
              }`}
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
          className="pt-3"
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
    <table className="w-full border-collapse">
      <caption className="pb-2 text-left">{caption}</caption>
      <thead>
        <tr>
          {columns.map((column) => (
            <th key={column.key} scope="col" className="border-b border-border text-left">
              {column.header}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {rows.map((row) => (
          <tr key={getRowKey(row)}>
            {columns.map((column) => (
              <td key={column.key} className="border-b border-border px-5 py-4">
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
    <nav aria-label="Pagination" className="flex items-center gap-3">
      <button
        type="button"
        onClick={onPrevious}
        disabled={!hasPrevious}
        aria-label="Previous page"
        className="cursor-pointer disabled:cursor-not-allowed disabled:opacity-60"
      >
        Previous
      </button>
      <span aria-live="polite">{summary}</span>
      <button
        type="button"
        onClick={onNext}
        disabled={!hasNext}
        aria-label="Next page"
        className="cursor-pointer disabled:cursor-not-allowed disabled:opacity-60"
      >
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
    <figure className="m-0">
      <figcaption className="flex items-center justify-between">
        <span>{filename ?? language}</span>
        <Button variant="secondary" onClick={onCopy}>
          Copy
        </Button>
      </figcaption>
      <pre
        aria-label={`${language} code sample`}
        tabIndex={0}
        className="overflow-x-auto rounded-md bg-surface-sunken p-3"
      >
        <code>{code}</code>
      </pre>
      <span role="status" aria-live="polite">
        {copied ?? ''}
      </span>
    </figure>
  );
}

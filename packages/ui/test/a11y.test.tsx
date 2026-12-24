import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { userEvent } from '@testing-library/user-event';
import { useState } from 'react';

afterEach(cleanup);
import {
  Button,
  CodeBlock,
  DataTable,
  Dialog,
  Field,
  Input,
  LinkButton,
  Pagination,
  StatusBadge,
  Tabs,
  UnknownValue,
} from '../src/index.js';

function attr(el: Element | null, name: string): string | null {
  return el?.getAttribute(name) ?? null;
}

describe('primitives', () => {
  it('exposes an accessible name and busy state on the button', async () => {
    const onClick = vi.fn();
    const user = userEvent.setup();
    render(
      <Button loading onClick={onClick}>
        Save
      </Button>,
    );
    const button = screen.getByRole('button', { name: /save/i }) as HTMLButtonElement;
    expect(attr(button, 'aria-busy')).toBe('true');
    expect(button.disabled).toBe(true);
    await user.click(button).catch(() => undefined);
    expect(onClick).not.toHaveBeenCalled();
  });

  it('renders a link, not a button, for navigation', () => {
    render(<LinkButton href="/docs">Read the docs</LinkButton>);
    const link = screen.getByRole('link', { name: 'Read the docs' });
    expect(attr(link, 'href')).toBe('/docs');
  });

  it('never depends on colour alone for status, and shows unknown as a dash', () => {
    render(
      <>
        <StatusBadge tone="live">live</StatusBadge>
        <StatusBadge tone="demo">demo</StatusBadge>
        <UnknownValue />
      </>,
    );
    expect(attr(screen.getByText('live'), 'data-tone')).toBe('live');
    expect(attr(screen.getByText('demo'), 'data-tone')).toBe('demo');
    expect(screen.queryByLabelText(/not available/i)).not.toBeNull();
  });
});

describe('forms', () => {
  it('associates a label, hint and error with the control', () => {
    render(
      <Field label="Full name" hint="As it should appear" error="Required" required>
        {({ inputId, describedBy, required }) => (
          <Input inputId={inputId} describedBy={describedBy} required={required} />
        )}
      </Field>,
    );
    const input = screen.getByLabelText(/full name/i);
    expect(attr(input, 'aria-required')).toBe('true');
    expect(attr(input, 'aria-describedby')).toBeTruthy();
    expect(screen.getByRole('alert').textContent).toContain('Required');
  });
});

describe('dialog', () => {
  function Harness({ onClose }: { onClose?: () => void }) {
    const [open, setOpen] = useState(false);
    return (
      <>
        <button type="button" onClick={() => setOpen(true)}>
          Open settings
        </button>
        <Dialog
          open={open}
          onClose={() => {
            setOpen(false);
            onClose?.();
          }}
          title="Confirm"
          footer={
            <button type="button" onClick={() => setOpen(false)}>
              Close
            </button>
          }
        >
          <p>Body</p>
        </Dialog>
      </>
    );
  }

  it('traps focus, closes on Escape, and restores focus to the opener', async () => {
    const onClose = vi.fn();
    const user = userEvent.setup();
    render(<Harness onClose={onClose} />);
    const opener = screen.getByRole('button', { name: 'Open settings' });
    await user.click(opener);
    const dialog = screen.getByRole('dialog', { name: 'Confirm' });
    expect(attr(dialog, 'aria-modal')).toBe('true');
    expect(dialog.contains(document.activeElement)).toBe(true);
    expect((opener as HTMLElement).inert).toBe(true);
    await user.keyboard('{Escape}');
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(document.activeElement).toBe(opener);
    expect((opener as HTMLElement).inert).not.toBe(true);
  });

  it('closes from outside, unless something would be lost', async () => {
    const onClose = vi.fn();
    const user = userEvent.setup();
    const { rerender } = render(
      <Dialog open onClose={onClose} title="Saved key" closable={false}>
        <input aria-label="Key" />
        <button type="button" data-autofocus>
          Done
        </button>
      </Dialog>,
    );
    const outside = () => screen.getByRole('dialog').parentElement as HTMLElement;
    expect(document.activeElement?.textContent).toBe('Done');
    expect(screen.queryByRole('button', { name: 'Close this window' })).toBeNull();
    await user.keyboard('{Escape}');
    await user.click(outside());
    expect(onClose).not.toHaveBeenCalled();
    rerender(
      <Dialog open onClose={onClose} title="Saved key">
        <p>Body</p>
      </Dialog>,
    );
    await user.click(outside());
    await user.click(screen.getByRole('button', { name: 'Close this window' }));
    expect(onClose).toHaveBeenCalledTimes(2);
  });
});

describe('tabs', () => {
  it('uses tab roles, selection and arrow-key navigation', async () => {
    const user = userEvent.setup();
    function Harness() {
      const [active, setActive] = useState('a');
      return (
        <Tabs
          activeId={active}
          onChange={setActive}
          items={[
            { id: 'a', label: 'Overview', panel: <p>Overview panel</p> },
            { id: 'b', label: 'Activity', panel: <p>Activity panel</p> },
          ]}
        />
      );
    }
    render(<Harness />);
    const tablist = screen.getByRole('tablist');
    const tabs = within(tablist).getAllByRole('tab');
    expect(attr(tabs[0] ?? null, 'aria-selected')).toBe('true');
    tabs[0]?.focus();
    await user.keyboard('{ArrowRight}');
    expect(attr(screen.getByRole('tab', { name: 'Activity' }), 'aria-selected')).toBe('true');
    expect(screen.getByRole('tabpanel').textContent).toContain('Activity panel');
    expect(document.activeElement).toBe(screen.getByRole('tab', { name: 'Activity' }));
    await user.keyboard('{Home}');
    expect(document.activeElement).toBe(screen.getByRole('tab', { name: 'Overview' }));
  });
});

describe('data table and pagination', () => {
  it('renders a caption, scoped headers and an explicit empty state', () => {
    const columns = [
      { key: 'id', header: 'Request', render: (row: { id: string }) => row.id },
      { key: 'status', header: 'Status', render: (row: { id: string }) => row.id },
    ];
    const { rerender } = render(
      <DataTable
        caption="Recent requests"
        columns={columns}
        rows={[{ id: 'req_1' }]}
        getRowKey={(r) => r.id}
      />,
    );
    expect(screen.queryByRole('table')).not.toBeNull();
    expect(screen.getByText('Recent requests')).not.toBeNull();
    expect(screen.getAllByRole('columnheader')).toHaveLength(2);
    rerender(
      <DataTable
        caption="Recent requests"
        columns={columns}
        rows={[]}
        getRowKey={(r) => r.id}
        emptyMessage="No requests yet."
      />,
    );
    expect(screen.getByRole('status').textContent).toContain('No requests yet.');
  });

  it('disables pagination controls at the bounds', () => {
    render(
      <Pagination
        hasPrevious={false}
        hasNext
        onPrevious={() => {}}
        onNext={() => {}}
        summary="24 results"
      />,
    );
    expect(
      (screen.getByRole('button', { name: 'Previous page' }) as HTMLButtonElement).disabled,
    ).toBe(true);
    expect((screen.getByRole('button', { name: 'Next page' }) as HTMLButtonElement).disabled).toBe(
      false,
    );
  });
});

describe('code block', () => {
  it('copies code verbatim, including numeric keys and bitwise expressions', async () => {
    const writes: string[] = [];
    Object.defineProperty(navigator, 'clipboard', {
      configurable: true,
      value: { writeText: async (text: string) => void writes.push(text) },
    });
    render(
      <CodeBlock language="python" filename="example.py" code={'1 | 2\n{1: "numeric key"}'} />,
    );
    fireEvent.click(screen.getByRole('button', { name: 'Copy' }));
    expect(await screen.findByText('Copied')).not.toBeNull();
    expect(writes[0]).toBe('1 | 2\n{1: "numeric key"}');
  });
});

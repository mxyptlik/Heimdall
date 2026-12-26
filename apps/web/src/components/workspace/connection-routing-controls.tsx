'use client';

import { Dialog } from '@heimdall/ui';
import { useEffect, useRef, useState, useTransition } from 'react';
import type { ActionState } from '@/lib/action-state';
import { reorderConnections, setModelOff } from '@/lib/workspace-actions';
import type { ConnectionWithUsage } from '@/lib/workspace-api';
import { ModelList } from './model-list';
import { useToast } from './toast';

const NO_ANSWER = 'No answer came back. Reload the page to see whether it was saved.';

/** Runs one change at a time, so a second click cannot overwrite or repeat the first. */
function useOneAtATime() {
  const [pending, start] = useTransition();
  const [error, setError] = useState<string | null>(null);
  const busy = useRef(false);
  const toast = useToast();
  function run(
    action: (before: ActionState | null, form: FormData) => Promise<ActionState>,
    fields: Record<string, string>,
  ) {
    if (busy.current) return;
    busy.current = true;
    const form = new FormData();
    for (const [name, value] of Object.entries(fields)) form.set(name, value);
    setError(null);
    start(async () => {
      try {
        const result = await action(null, form);
        if (result.ok) toast(result.message);
        else setError(result.message);
      } catch {
        setError(NO_ANSWER);
      } finally {
        busy.current = false;
      }
    });
  }
  return { run, pending, error, clear: () => setError(null) };
}

/** Moving connections up and down. The whole list is sent each time, as the server asks. */
export function useConnectionOrder(workspace: string, ids: readonly string[]) {
  const { run, pending, error } = useOneAtATime();
  const pressed = useRef<HTMLButtonElement | null>(null);
  const order = ids.join(',');

  // Moving a row can drop the keyboard's place; put it back on the button that was pressed.
  useEffect(() => {
    if (pressed.current && document.activeElement === document.body) pressed.current.focus();
  }, [order]);

  function move(from: number, by: -1 | 1, button: HTMLButtonElement) {
    const next = [...ids];
    const moved = next[from];
    const other = next[from + by];
    if (moved === undefined || other === undefined) return;
    next[from] = other;
    next[from + by] = moved;
    pressed.current = button;
    run(reorderConnections, { workspace, order: next.join(',') });
  }
  return { move, pending, error };
}

export function MoveButtons({
  label,
  at,
  count,
  pending,
  move,
}: {
  label: string;
  at: number;
  count: number;
  pending: boolean;
  move: (from: number, by: -1 | 1, button: HTMLButtonElement) => void;
}) {
  return (
    <span className="flex gap-1">
      {([-1, 1] as const).map((by) => {
        const off = pending || (by < 0 ? at === 0 : at === count - 1);
        const way = by < 0 ? 'up' : 'down';
        return (
          // `aria-disabled` rather than `disabled`, which would drop keyboard focus.
          <button
            key={by}
            type="button"
            className="hd-btn hd-btn--quiet"
            aria-label={`Move ${label} ${way}`}
            aria-disabled={off}
            onClick={(event) => {
              if (!off) move(at, by, event.currentTarget);
            }}
          >
            <span aria-hidden="true">{by < 0 ? '↑' : '↓'}</span>
          </button>
        );
      })}
    </span>
  );
}

/** Turn single models off, or back on, for one connection. Each tick is saved at once. */
export function ConnectionModels({
  workspace,
  connection,
}: {
  workspace: string;
  connection: ConnectionWithUsage;
}) {
  const [open, setOpen] = useState(false);
  const { run, pending, error, clear } = useOneAtATime();
  const off = connection.models_off ?? [];
  const set = (model: string, turnOff: boolean) =>
    run(setModelOff, {
      workspace,
      connection: connection.id,
      model,
      off: String(turnOff),
    });
  return (
    <>
      <button
        type="button"
        className="hd-btn hd-btn--quiet"
        aria-label={`Models on ${connection.label}`}
        onClick={() => {
          clear();
          setOpen(true);
        }}
      >
        Models
      </button>
      <Dialog
        open={open}
        title={`Models on “${connection.label}”`}
        closable={!pending}
        onClose={() => setOpen(false)}
      >
        {open ? (
          <div className="grid gap-4">
            <p>Tick a model to stop this connection being used for it.</p>
            <p role="status" className="hd-hint">
              {pending ? 'Saving…' : `${off.length} turned off`}
            </p>
            {error ? (
              <p role="alert" className="hd-error">
                {error}
              </p>
            ) : null}
            {off.length > 0 ? (
              <ul className="hd-picked" aria-label="Turned off">
                {off.map((model) => (
                  <li key={model}>
                    {model}
                    <button
                      type="button"
                      aria-label={`Turn on ${model}`}
                      aria-disabled={pending}
                      onClick={() => set(model, false)}
                    >
                      ×
                    </button>
                  </li>
                ))}
              </ul>
            ) : null}
            <ModelList picked={off} onPick={set} workspace={workspace} />
            <div className="hd-dialog-end">
              <button
                type="button"
                className="hd-btn hd-btn--quiet"
                disabled={pending}
                onClick={() => setOpen(false)}
              >
                Done
              </button>
            </div>
          </div>
        ) : null}
      </Dialog>
    </>
  );
}

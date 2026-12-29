'use client';

import { Dialog } from '@heimdall/ui';
import { useEffect, useRef, useState, useTransition } from 'react';
import type { ActionState } from '@/lib/action-state';
import { reorderConnections, setModelOff } from '@/lib/workspace-actions';
import type { ConnectionWithUsage } from '@/lib/workspace-api';
import { MOST_PICKED, ModelList } from './model-list';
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
  return { run, pending, error };
}

/**
 * Saves model switches in the order they were made, one request at a time. A tick made while one
 * is being saved waits its turn and shows as ticked meanwhile.
 */
function useModelSwitches(workspace: string, connection: string) {
  const [pending, start] = useTransition();
  const [error, setError] = useState<string | null>(null);
  const [wanted, setWanted] = useState<ReadonlyMap<string, boolean>>(new Map());
  const queue = useRef<[string, boolean][]>([]);
  const busy = useRef(false);
  const toast = useToast();

  async function drain() {
    for (let next = queue.current.shift(); next; next = queue.current.shift()) {
      const [model, off] = next;
      const form = new FormData();
      const fields = { workspace, connection, model, off: String(off) };
      for (const [name, value] of Object.entries(fields)) form.set(name, value);
      try {
        const result = await setModelOff(null, form);
        if (result.ok) toast(result.message);
        else setError(result.message);
      } catch {
        setError(NO_ANSWER);
      }
    }
    busy.current = false;
    start(() => setWanted(new Map()));
  }

  function set(model: string, off: boolean) {
    queue.current.push([model, off]);
    setWanted((before) => new Map(before).set(model, off));
    if (busy.current) return;
    busy.current = true;
    setError(null);
    start(drain);
  }
  return { set, wanted, pending, error, clear: () => setError(null) };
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
    run(reorderConnections, { workspace, order: next.join(','), seen: order });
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
  const { set, wanted, pending, error, clear } = useModelSwitches(workspace, connection.id);
  const off = connection.models_off ?? [];
  const ticked = [
    ...off.filter((model) => wanted.get(model) !== false),
    ...[...wanted].filter(([model, on]) => on && !off.includes(model)).map(([model]) => model),
  ];
  const list = useRef<HTMLUListElement>(null);
  const status = useRef<HTMLParagraphElement>(null);
  const turnedOn = useRef<number | null>(null);
  const saved = off.join('\n');

  // The button that was pressed goes with its row; move on to the next one, or the count.
  useEffect(() => {
    const at = turnedOn.current;
    const active = document.activeElement;
    if (at === null || (active !== document.body && active?.tagName !== 'DIALOG')) return;
    turnedOn.current = null;
    const buttons = list.current?.querySelectorAll('button');
    (buttons?.[Math.min(at, buttons.length - 1)] ?? status.current)?.focus();
  }, [saved]);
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
            <p ref={status} tabIndex={-1} role="status" className="hd-hint">
              {pending ? 'Saving…' : `${off.length} turned off`}
            </p>
            {ticked.length >= MOST_PICKED ? (
              <p className="hd-notice">
                {ticked.length} models are turned off, the most this list can tick. Turn one on to
                turn another off.
              </p>
            ) : null}
            {error ? (
              <p role="alert" className="hd-error">
                {error}
              </p>
            ) : null}
            {off.length > 0 ? (
              <ul ref={list} className="hd-picked" aria-label="Turned off">
                {off.map((model, at) => (
                  <li key={model}>
                    {model}
                    <button
                      type="button"
                      aria-label={`Turn on ${model}`}
                      onClick={() => {
                        turnedOn.current = at;
                        set(model, false);
                      }}
                    >
                      ×
                    </button>
                  </li>
                ))}
              </ul>
            ) : null}
            <ModelList workspace={workspace} picked={ticked} onPick={set} />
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

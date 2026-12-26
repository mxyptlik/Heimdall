'use client';

import { useContext, useEffect, useRef, useState } from 'react';
import { targetKey, targetName } from '@/lib/connection-targets';
import type { ConnectionTargetChoice } from '@/lib/workspace-api';
import { MoveButtons } from './connection-routing-controls';
import { FormState } from './save-hold';

/**
 * Tick providers or provider groups, sent as `targets`, one on each line. With `ordered` the
 * ticked ones can also be moved up and down.
 */
export function TargetPicker({
  legend,
  choices,
  initial,
  ordered = false,
}: {
  legend: string;
  choices: readonly ConnectionTargetChoice[];
  initial: readonly string[];
  ordered?: boolean;
}) {
  const [picked, setPicked] = useState(initial);
  const { changed } = useContext(FormState);
  const pressed = useRef<HTMLButtonElement | null>(null);
  const known = choices.map(targetKey);
  // A saved one that cannot be chosen now is still listed, so it is not lost unseen.
  const all = [...known, ...initial.filter((each) => !known.includes(each))];
  const name = (key: string) => targetName(key, choices);

  // Moving a row can drop the keyboard's place; put it back on the button that was pressed.
  useEffect(() => {
    if (pressed.current && document.activeElement === document.body) pressed.current.focus();
    pressed.current = null;
  }, [picked]);

  function set(next: readonly string[]) {
    setPicked(next);
    changed();
  }
  function move(from: number, by: -1 | 1, button: HTMLButtonElement) {
    const next = [...picked];
    const [moved] = next.splice(from, 1);
    if (moved === undefined) return;
    next.splice(from + by, 0, moved);
    pressed.current = button;
    set(next);
  }
  return (
    <fieldset className="hd-set">
      <legend>{legend}</legend>
      <input type="hidden" name="targets" value={picked.join('\n')} />
      <div className="hd-chips">
        {all.map((key) => (
          <label key={key} className="hd-chip">
            <input
              type="checkbox"
              aria-label={known.includes(key) ? name(key) : `${name(key)} (Not available now)`}
              checked={picked.includes(key)}
              onChange={(event) =>
                set(event.target.checked ? [...picked, key] : picked.filter((one) => one !== key))
              }
            />
            <span>
              {name(key)}
              {known.includes(key) ? null : <small> Not available now</small>}
            </span>
          </label>
        ))}
      </div>
      {ordered && picked.length > 0 ? (
        <ol className="grid gap-2" aria-label="Order, first is tried first">
          {picked.map((key, at) => (
            <li key={key} className="flex items-center gap-3">
              <span className="min-w-0 flex-1">
                {at + 1}. {name(key)}
              </span>
              <MoveButtons
                label={name(key)}
                at={at}
                count={picked.length}
                pending={false}
                move={move}
              />
            </li>
          ))}
        </ol>
      ) : null}
    </fieldset>
  );
}

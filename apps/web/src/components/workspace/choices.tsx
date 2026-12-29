'use client';

import { useId, useState } from 'react';
import type { ReactNode } from 'react';

/** One choice out of a few, each with a line saying what it means. */
export function RadioCards({
  name,
  legend,
  options,
  initial,
  onPick,
}: {
  name: string;
  legend: string;
  options: readonly { value: string; name: string; can?: string; disabled?: boolean }[];
  initial: string;
  onPick?: (value: string) => void;
}) {
  return (
    <fieldset className="hd-set">
      <legend>{legend}</legend>
      <div className="hd-cards">
        {options.map((option) => (
          <label key={option.value} className="hd-card">
            <input
              type="radio"
              name={name}
              aria-label={option.name}
              value={option.value}
              disabled={option.disabled}
              defaultChecked={option.value === initial}
              onChange={() => onPick?.(option.value)}
            />
            <span>
              <strong>{option.name}</strong>
              {option.can ? <small>{option.can}</small> : null}
            </span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}

/** Common amounts to click, or one of your own. Sends '' for no limit. */
export function AmountChoice({
  name,
  legend,
  none,
  amounts,
  show,
  initial,
  min,
  max,
  step,
  unit,
  children,
}: {
  name: string;
  legend: string;
  none: string;
  amounts: readonly string[];
  show: (amount: string) => string;
  initial: string;
  min: number;
  max: number;
  step: string;
  unit: string;
  /** Shown once there is a limit. */
  children?: ReactNode;
}) {
  const id = useId();
  const [picked, setPicked] = useState(
    initial === '' || amounts.includes(initial) ? initial : 'other',
  );
  const [own, setOwn] = useState(amounts.includes(initial) ? '' : initial);
  return (
    <fieldset className="hd-set">
      <legend>{legend}</legend>
      <div className="hd-chips">
        {['', ...amounts, 'other'].map((amount) => (
          <label key={amount} className="hd-chip">
            <input
              type="radio"
              name={`${id}-choice`}
              aria-label={amount === '' ? none : amount === 'other' ? 'Other' : show(amount)}
              checked={picked === amount}
              onChange={() => setPicked(amount)}
            />
            <span>{amount === '' ? none : amount === 'other' ? 'Other…' : show(amount)}</span>
          </label>
        ))}
      </div>
      {picked === 'other' ? (
        <div className="hd-field mt-3">
          <label htmlFor={id}>{unit}</label>
          <input
            id={id}
            type="number"
            inputMode="decimal"
            required
            min={min}
            max={max}
            step={step}
            value={own}
            onChange={(event) => setOwn(event.target.value)}
          />
        </div>
      ) : null}
      <input type="hidden" name={name} value={picked === 'other' ? own : picked} />
      {picked === '' ? null : children}
    </fieldset>
  );
}

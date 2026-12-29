'use client';

import { useEffect, useRef } from 'react';
import type { ReactNode } from 'react';
import type { CheckState } from '@/lib/connection-controls';

export function TriCheckbox({
  id,
  label,
  ariaLabel,
  state,
  onChange,
  disabled = false,
  className = 'flex cursor-pointer items-start gap-3',
  labelClassName = '',
}: {
  id: string;
  label: ReactNode;
  ariaLabel?: string;
  state: CheckState;
  onChange: (checked: boolean) => void;
  disabled?: boolean;
  className?: string;
  labelClassName?: string;
}) {
  const ref = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (ref.current) ref.current.indeterminate = state === 'mixed';
  }, [state]);

  return (
    <label htmlFor={id} className={className}>
      <input
        ref={ref}
        id={id}
        type="checkbox"
        aria-label={ariaLabel}
        checked={state === 'checked'}
        aria-checked={state === 'mixed' ? 'mixed' : state === 'checked'}
        disabled={disabled}
        onChange={(event) => onChange(event.target.checked)}
        className="mt-1.5 shrink-0"
      />
      <span className={labelClassName}>{label}</span>
    </label>
  );
}

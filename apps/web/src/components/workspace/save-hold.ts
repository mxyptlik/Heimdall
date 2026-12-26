'use client';

import { createContext, useCallback, useState } from 'react';

/**
 * What a control inside a form can tell the form. `hold` stops it being saved until the returned
 * function is called. `changed` says something changed that fires no change event.
 */
export const FormState = createContext<{ hold: () => () => void; changed: () => void }>({
  hold: () => () => {},
  changed: () => {},
});

export function useFormState(changed: () => void = () => {}) {
  const [holds, setHolds] = useState(0);
  const hold = useCallback(() => {
    setHolds((n) => n + 1);
    return () => setHolds((n) => n - 1);
  }, []);
  return { held: holds > 0, state: { hold, changed } };
}

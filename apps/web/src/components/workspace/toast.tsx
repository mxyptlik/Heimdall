'use client';

import { createContext, useCallback, useContext, useEffect, useState } from 'react';
import type { ReactNode } from 'react';

const Toast = createContext<(message: string) => void>(() => undefined);

/** Says what was just done, at the top of the screen, for a few seconds. */
export const useToast = () => useContext(Toast);

export function Toaster({ children }: { children: ReactNode }) {
  const [shown, setShown] = useState<{ message: string; at: number } | null>(null);
  const show = useCallback((message: string) => setShown({ message, at: Date.now() }), []);
  useEffect(() => {
    if (!shown) return;
    // Longer messages stay longer, so they can be read.
    const timer = setTimeout(() => setShown(null), 4000 + shown.message.length * 50);
    return () => clearTimeout(timer);
  }, [shown]);
  return (
    <Toast.Provider value={show}>
      {children}
      <div role="status" className="hd-toast-area">
        {shown ? (
          <div key={shown.at} className="hd-toast">
            <span>{shown.message}</span>
            <button type="button" aria-label="Dismiss" onClick={() => setShown(null)}>
              ×
            </button>
          </div>
        ) : null}
      </div>
    </Toast.Provider>
  );
}

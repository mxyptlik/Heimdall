import { defineConfig } from 'vitest/config';
import react from '@vitejs/plugin-react';
import { fileURLToPath } from 'node:url';

export default defineConfig({
  // Next.js uses `jsx: preserve`; the React plugin supplies the JSX transform
  // for tests without changing the app's tsconfig.
  plugins: [react()],
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
      // The public shell uses next/link; tests render a plain anchor instead.
      'next/link': fileURLToPath(new URL('./test/helpers/next-link.tsx', import.meta.url)),
    },
  },
  test: {
    environment: 'jsdom',
    include: ['test/**/*.test.ts', 'test/**/*.test.tsx'],
    // Several suites compile Tailwind through the real PostCSS plugin or build
    // large trees in jsdom. Both are seconds of work on an idle host and much more
    // when files run in parallel, so the clock is not allowed to decide
    // correctness; the assertions still guard it.
    testTimeout: 30000,
    hookTimeout: 30000,
  },
});

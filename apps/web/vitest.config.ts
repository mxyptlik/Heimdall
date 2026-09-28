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
  },
});

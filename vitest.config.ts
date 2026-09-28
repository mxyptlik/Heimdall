import { defineConfig } from 'vitest/config';

export default defineConfig({
  test: {
    passWithNoTests: true,
    include: ['**/*.test.ts'],
    exclude: [
      'deepseek-harness/**',
      '.pnpm-store/**',
      '**/node_modules/**',
      '**/dist/**',
      // Other agents' git worktrees live under .kilo/; they are separate
      // checkouts and must not be collected by this repo's test runner.
      '.kilo/**',
      // The UI and console packages have their own vitest configurations
      // (JSX/React environment) and run via their own filter scripts.
      'apps/web/**',
      'packages/ui/**',
    ],
  },
});

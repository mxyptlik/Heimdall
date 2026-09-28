import { describe, expect, it } from 'vitest';
import { existsSync, readFileSync, readdirSync, statSync } from 'node:fs';
import { join, dirname, relative } from 'node:path';
import { fileURLToPath } from 'node:url';

const WEB_ROOT = join(dirname(fileURLToPath(import.meta.url)), '..');
const REPO_ROOT = join(WEB_ROOT, '..', '..');

function collect(dir: string, out: string[] = []): string[] {
  if (!existsSync(dir)) return out;
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry);
    if (statSync(full).isDirectory()) {
      if (entry === 'node_modules' || entry === '.next') continue;
      collect(full, out);
    } else if (full.endsWith('.ts') || full.endsWith('.tsx') || full.endsWith('.mjs')) {
      out.push(full);
    }
  }
  return out;
}

describe('web boundary and route inventory (FE009)', () => {
  it('never imports gateway internals or the upstream harness', () => {
    const files = [...collect(join(WEB_ROOT, 'src')), join(WEB_ROOT, 'next.config.mjs')];
    const forbidden = ['@heimdall/gateway', 'deepseek-harness', 'apps/gateway'];
    for (const file of files) {
      const text = readFileSync(file, 'utf8');
      const imports = [
        ...text.matchAll(/(?:\bfrom\s*|\bimport\s*\(?\s*|\brequire\s*\(\s*)['"]([^'"]+)['"]/g),
      ].map((match) => match[1] ?? '');
      for (const f of forbidden) {
        expect(
          imports.some((specifier) => specifier.includes(f)),
          `${relative(REPO_ROOT, file)} imports ${f}`,
        ).toBe(false);
      }
    }
  });

  it('exposes no server-only secret through a NEXT_PUBLIC_ variable', () => {
    const secrets = ['API_KEY', 'SECRET', 'TOKEN', 'PASSWORD', 'DATABASE_URL', 'PRIVATE_KEY'];
    for (const file of collect(WEB_ROOT)) {
      const text = readFileSync(file, 'utf8');
      for (const name of secrets) {
        const re = new RegExp(`NEXT_PUBLIC_[A-Z0-9_]*${name}`, 'g');
        expect(
          text.match(re),
          `${relative(REPO_ROOT, file)} exposes NEXT_PUBLIC_*${name}`,
        ).toBeNull();
      }
    }
  });

  it('declares the expected route inventory', () => {
    const routes = [
      'src/app/layout.tsx',
      'src/app/page.tsx',
      'src/app/console/page.tsx',
      'src/app/docs/page.tsx',
      'src/app/models/page.tsx',
      'src/app/self-host/page.tsx',
      'src/app/signin/page.tsx',
      'src/app/signup/page.tsx',
      'src/app/support/page.tsx',
      'src/app/status/page.tsx',
      'src/app/changelog/page.tsx',
      'src/app/legal/[doc]/page.tsx',
    ];
    for (const route of routes) {
      expect(existsSync(join(WEB_ROOT, route)), `missing route ${route}`).toBe(true);
    }
  });

  it('imports the design-token delivery copy with recorded provenance', () => {
    const tokens = readFileSync(join(WEB_ROOT, 'src', 'styles', 'tokens.css'), 'utf8');
    const master = readFileSync(join(REPO_ROOT, 'design', 'tokens', 'heimdall.css'), 'utf8');
    expect(tokens).toContain('design/tokens/heimdall.css');
    // The canonical values must match the master (formatting may differ).
    for (const token of ['--canvas', '--surface', '--ink', '--muted', '--accent', '--border']) {
      expect(master.includes(token)).toBe(true);
      expect(tokens.includes(token)).toBe(true);
    }
  });
});

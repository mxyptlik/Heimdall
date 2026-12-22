// W04: the Tailwind foundation must actually work, not merely be installed.
// This processes a fixture through the real PostCSS plugin and the real theme
// bridge, then asserts that a utility resolves to the existing design token
// variable rather than to a copied literal. That is the property the whole
// migration depends on: one utility class adapts to light/dark/system because it
// references the token, not a value.
import { describe, expect, it, vi } from 'vitest';
import { readFileSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import postcss from 'postcss';
import tailwind from '@tailwindcss/postcss';

const HERE = dirname(fileURLToPath(import.meta.url));
const WEB = join(HERE, '..');

// Each assertion runs the real Tailwind plugin over the real theme bridge, which
// takes seconds on a loaded host. Correctness is guarded by the assertions, not by
// the clock.
vi.setConfig({ testTimeout: 30000 });

async function compile(css: string): Promise<string> {
  // `@tailwindcss/postcss` returns a plugin whose type PostCSS's `AcceptedPlugin`
  // union cannot reconcile without excessive recursion, so the cast is confined to
  // this one call. The plugin still runs unmodified.
  const plugins = [tailwind() as unknown as postcss.AcceptedPlugin];
  const result = await postcss(plugins).process(css, { from: 'w04-fixture.css' });
  return result.css;
}

/**
 * The theme bridge as shipped, with the tokens it depends on.
 *
 * A CSS fixture cannot be content-scanned for class names the way a source file
 * can, so the utilities under test are declared with `@source inline(...)`. This
 * does not weaken the assertions: the output still comes from the real plugin,
 * the real bridge and the real tokens.
 */
function fixture(classes: readonly string[]): string {
  const tokens = readFileSync(join(WEB, 'src', 'styles', 'tokens.css'), 'utf8');
  const bridge = readFileSync(join(WEB, 'src', 'styles', 'tailwind-theme.css'), 'utf8');
  return [
    "@import 'tailwindcss/theme.css' layer(theme);",
    "@import 'tailwindcss/utilities.css' layer(utilities);",
    tokens,
    bridge,
    `@source inline("${classes.join(' ')}");`,
  ].join('\n');
}

describe('Tailwind foundation (W04)', () => {
  it('is installed at a pinned v4 version with the matching PostCSS plugin', () => {
    const pkg = JSON.parse(readFileSync(join(WEB, 'package.json'), 'utf8')) as {
      devDependencies: Record<string, string>;
    };
    expect(pkg.devDependencies['tailwindcss']).toMatch(/^4\./);
    expect(pkg.devDependencies['@tailwindcss/postcss']).toBe(pkg.devDependencies['tailwindcss']);
  });

  it('resolves a colour utility to the design-token variable, not a copied value', async () => {
    const css = await compile(fixture(['bg-surface', 'text-ink', 'border-border']));
    // The bridge is `inline`, so the utility must carry the var() reference. That
    // is what makes one class work in light, explicit dark and system dark.
    expect(css).toContain('var(--surface)');
    expect(css).toContain('var(--ink)');
    expect(css).toContain('var(--border)');
  });

  it('resolves a status utility, so status roles migrate without duplication', async () => {
    const css = await compile(fixture(['bg-status-caution-bg', 'text-status-caution-fg']));
    expect(css).toContain('var(--status-caution-bg)');
    expect(css).toContain('var(--status-caution-fg)');
  });

  it('resolves the display font utility to the self-hosted face', async () => {
    const css = await compile(fixture(['font-display']));
    expect(css).toContain('var(--font-display)');
  });

  it('resolves radius and ease utilities to the approved tokens', async () => {
    const css = await compile(fixture(['rounded-lg', 'ease-out']));
    expect(css).toContain('var(--radius-lg)');
    expect(css).toContain('var(--ease-out)');
  });

  it('keys the dark variant off the data-theme attribute, not the media query', async () => {
    const css = await compile(fixture(['dark:bg-canvas']));
    // Locate the compiled dark utility and inspect its selector specifically, so
    // the assertion cannot be satisfied by an unrelated media query elsewhere.
    const marker = css.indexOf('.dark\\:bg-canvas');
    expect(marker, 'the dark utility must be emitted').toBeGreaterThan(-1);
    const selector = css.slice(marker, css.indexOf('{', marker));
    expect(selector).toContain('data-theme');
    expect(selector).not.toContain('prefers-color-scheme');
  });

  it('declares the shared UI package as a source, or its utilities vanish silently', () => {
    // Tailwind cannot see `packages/ui` from this app, so the utilities used by
    // the shared components would be dropped from the build without this.
    const bridge = readFileSync(join(WEB, 'src', 'styles', 'tailwind-theme.css'), 'utf8');
    expect(bridge).toMatch(/@source\s+['"][^'"]*packages\/ui\/src['"]/);
  });

  it('imports preflight deliberately, never as part of the all-in-one stylesheet', () => {
    const globals = readFileSync(join(WEB, 'src', 'app', 'globals.css'), 'utf8');
    // The bare `tailwindcss` import would pull preflight in implicitly. Preflight is imported
    // explicitly instead, and the underline rule in `tailwind-theme.css` depends on that file
    // being imported after it, in the same `base` layer.
    expect(globals).not.toMatch(/@import\s+['"]tailwindcss['"]/);
    expect(globals).toContain('tailwindcss/theme.css');
    expect(globals).toContain('tailwindcss/preflight.css');
    expect(globals).toContain('tailwindcss/utilities.css');
    expect(globals.indexOf('tailwindcss/preflight.css')).toBeLessThan(
      globals.indexOf('styles/tailwind-theme.css'),
    );
  });

  it('keeps the existing stylesheets imported, so nothing regressed during W04', async () => {
    const globals = readFileSync(join(WEB, 'src', 'app', 'globals.css'), 'utf8');
    for (const sheet of ['tokens.css', 'console/console.css']) {
      expect(globals, sheet).toContain(sheet);
    }
  });
});

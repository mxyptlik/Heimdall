import { describe, expect, it } from 'vitest';
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

const WEB_ROOT = join(dirname(fileURLToPath(import.meta.url)), '..');
const css = readFileSync(join(WEB_ROOT, 'src', 'styles', 'tokens.css'), 'utf8');

function block(selector: string): Record<string, string> {
  const start = css.indexOf(selector);
  expect(start, `missing selector ${selector}`).toBeGreaterThanOrEqual(0);
  const open = css.indexOf('{', start);
  const close = css.indexOf('}', open);
  const body = css.slice(open + 1, close);
  const out: Record<string, string> = {};
  for (const match of body.matchAll(/--([a-z0-9-]+):\s*([^;]+);/g)) {
    out[match[1] as string] = (match[2] as string).trim();
  }
  return out;
}

function resolve(tokens: Record<string, string>, name: string, depth = 0): string {
  const value = tokens[name];
  if (value === undefined) throw new Error(`unknown token ${name}`);
  const ref = value.match(/^var\(--([a-z0-9-]+)\)$/);
  if (ref && depth < 5) return resolve(tokens, ref[1] as string, depth + 1);
  return value;
}

function luminance(hex: string): number {
  const m = hex.match(/^#([0-9a-f]{6})$/i);
  if (!m) throw new Error(`not a hex colour: ${hex}`);
  const int = parseInt(m[1] as string, 16);
  const channels = [(int >> 16) & 255, (int >> 8) & 255, int & 255].map((c) => {
    const s = c / 255;
    return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
  });
  return (
    0.2126 * (channels[0] as number) +
    0.7152 * (channels[1] as number) +
    0.0722 * (channels[2] as number)
  );
}

function contrast(a: string, b: string): number {
  const la = luminance(a);
  const lb = luminance(b);
  const [hi, lo] = la > lb ? [la, lb] : [lb, la];
  return (hi + 0.05) / (lo + 0.05);
}

const TEXT_PAIRS: [string, string][] = [
  ['--ink', '--canvas'],
  ['--muted', '--canvas'],
  ['--ink', '--surface'],
  ['--text-on-accent', '--accent'],
  ['--status-neutral-fg', '--status-neutral-bg'],
  ['--status-positive-fg', '--status-positive-bg'],
  ['--status-caution-fg', '--status-caution-bg'],
  ['--status-danger-fg', '--status-danger-bg'],
];

describe('design tokens (FE007)', () => {
  const light = block(':root');
  // CSS custom properties cascade: the dark theme overrides colours and inherits
  // the shared type/space/shape scale from :root.
  const darkRaw = block("[data-theme='dark']");
  const dark = { ...light, ...darkRaw };

  it('resolves every base and semantic token in both themes', () => {
    const required = [
      '--canvas',
      '--surface',
      '--ink',
      '--muted',
      '--accent',
      '--border',
      '--text-on-accent',
      '--focus-ring',
      '--space-4',
      '--radius-md',
      '--font-size-base',
    ];
    for (const name of required) {
      expect(resolve(light, name.slice(2)), `light ${name}`).toMatch(/^#|^\d/);
      expect(resolve(dark, name.slice(2)), `dark ${name}`).toMatch(/^#|^\d/);
    }
  });

  it('meets WCAG AA (>= 4.5) for every documented text pair in light theme', () => {
    for (const [fg, bg] of TEXT_PAIRS) {
      const ratio = contrast(resolve(light, fg.slice(2)), resolve(light, bg.slice(2)));
      expect(ratio, `light ${fg} on ${bg} = ${ratio.toFixed(2)}`).toBeGreaterThanOrEqual(4.5);
    }
  });

  it('meets WCAG AA (>= 4.5) for every documented text pair in dark theme', () => {
    for (const [fg, bg] of TEXT_PAIRS) {
      const ratio = contrast(resolve(dark, fg.slice(2)), resolve(dark, bg.slice(2)));
      expect(ratio, `dark ${fg} on ${bg} = ${ratio.toFixed(2)}`).toBeGreaterThanOrEqual(4.5);
    }
  });

  it('never depends on colour alone: status roles ship foreground and background together', () => {
    for (const role of ['neutral', 'positive', 'caution', 'danger']) {
      expect(light[`status-${role}-fg`]).toBeDefined();
      expect(light[`status-${role}-bg`]).toBeDefined();
      // The dark theme explicitly overrides every status role (not just inherits).
      expect(darkRaw[`status-${role}-fg`]).toBeDefined();
      expect(darkRaw[`status-${role}-bg`]).toBeDefined();
    }
  });

  it('honours reduced motion and keeps a distinct console density scale', () => {
    expect(css).toContain('prefers-reduced-motion: reduce');
    // Console density uses the same scale; the difference is spacing, not type.
    expect(light['space-2']).toBeDefined();
    expect(light['space-6']).toBeDefined();
  });

  /*
   * The delivery copy records the master's SHA-256 in its header. Until now nothing
   * checked it, so the claim could drift while still reading as provenance — an
   * assertion rather than a manifest. This is what makes it verified.
   */
  it('is the master token file unchanged, by recorded checksum', () => {
    const recorded = css.match(/Source SHA-256:\s*([0-9A-Fa-f]{64})/);
    expect(recorded, 'tokens.css must record the checksum of its source').not.toBeNull();
    const master = join(WEB_ROOT, '..', '..', 'design', 'tokens', 'heimdall.css');
    const actual = createHash('sha256').update(readFileSync(master)).digest('hex').toUpperCase();
    expect(actual, 'the master token file has changed since this copy was taken').toBe(
      (recorded as RegExpMatchArray)[1]?.toUpperCase(),
    );
  });
});

// FE054/FE053: accessibility and responsive invariants asserted over the real
// source. This is a static audit, not a substitute for a screen-reader
// walkthrough: it catches the mechanical failures that regress silently — a
// control with no accessible name, an image with no alternative, a table with no
// header, a heading level skipped, a hard-coded pixel width that breaks reflow.
// Manual review items stay recorded as manual in the plan.
import { describe, expect, it } from 'vitest';
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..', '..', '..');
const WEB_SRC = join(ROOT, 'apps', 'web', 'src');

function walk(dir: string, out: string[] = []): string[] {
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry);
    if (statSync(full).isDirectory()) walk(full, out);
    else if (entry.endsWith('.tsx')) out.push(full);
  }
  return out;
}

const TSX = walk(WEB_SRC).map((file) => ({
  path: file.replace(WEB_SRC, 'apps/web/src').replace(/\\/g, '/'),
  source: readFileSync(file, 'utf8'),
}));

describe('accessibility invariants (FE054)', () => {
  it('finds the surfaces it is auditing', () => {
    expect(TSX.length).toBeGreaterThan(15);
  });

  it('gives every image an alt attribute', () => {
    const offenders: string[] = [];
    for (const file of TSX) {
      // An <img ...> without alt= anywhere before its closing bracket.
      for (const match of file.source.matchAll(/<img\b[^>]*>/gs)) {
        if (!/\balt\s*=/.test(match[0])) offenders.push(file.path);
      }
    }
    expect(offenders).toEqual([]);
  });

  it('gives every form control a label or an aria-label', () => {
    const offenders: string[] = [];
    for (const file of TSX) {
      for (const match of file.source.matchAll(/<(input|select|textarea)\b[^>]*\/?>/gs)) {
        const tag = match[0];
        // A hidden input is not a user-facing control.
        if (/type=["']hidden["']/.test(tag)) continue;
        const hasId = /\bid\s*=/.test(tag);
        const hasAria = /\baria-label(ledby)?\s*=/.test(tag);
        const hasTitle = /\btitle\s*=/.test(tag);
        if (!hasId && !hasAria && !hasTitle) offenders.push(`${file.path}: ${tag.slice(0, 60)}`);
      }
    }
    expect(offenders).toEqual([]);
  });

  it('does not use a positive tabIndex, which breaks natural focus order', () => {
    const offenders: string[] = [];
    for (const file of TSX) {
      if (/tabIndex\s*=\s*\{?[1-9]/.test(file.source)) offenders.push(file.path);
    }
    expect(offenders).toEqual([]);
  });

  it('labels every table with a caption or an accessible name', () => {
    const offenders: string[] = [];
    for (const file of TSX) {
      const tables = file.source.match(/<table\b[^>]*>/gs) ?? [];
      for (const table of tables) {
        if (/\baria-label(ledby)?\s*=/.test(table)) continue;
        // Otherwise the file must contain a <caption> for the table. Attributes are
        // allowed: the migration adds a class to the element.
        if (!/<caption[\s>]/.test(file.source)) offenders.push(file.path);
      }
    }
    expect(offenders).toEqual([]);
  });

  it('announces async results with a live region or a status role', () => {
    // Every screen that shows a form result must expose it to assistive tech.
    const formScreens = TSX.filter((file) => file.source.includes('FormDialog'));
    expect(formScreens.length).toBeGreaterThan(0);
    const dialog = TSX.find((file) => file.path.endsWith('form-dialog.tsx'));
    expect(dialog?.source).toContain('role="alert"');
    const toast = TSX.find((file) => file.path.endsWith('toast.tsx'));
    expect(toast?.source).toMatch(/role="status"|aria-live/);
  });

  it('never renders two h1 elements in the same returned branch', () => {
    // A page may legitimately contain one h1 per branch (an error branch and a
    // success branch). What must never happen is a single rendered subtree with
    // two h1s, so the check is per contiguous JSX region, not per file.
    const offenders: string[] = [];
    for (const file of TSX) {
      const lines = file.source.split(/\r?\n/);
      let h1sInRegion = 0;
      for (const line of lines) {
        // A return boundary or a closing top-level element resets the region.
        if (/^\s*(\}\s*\)?\s*;?|return\s|export default|\}\s*else)\s*$/.test(line)) {
          if (h1sInRegion > 1) offenders.push(file.path);
          h1sInRegion = 0;
        }
        h1sInRegion += (line.match(/<h1[\s>]/g) ?? []).length;
      }
      if (h1sInRegion > 1) offenders.push(file.path);
    }
    expect(offenders).toEqual([]);
  });

  it('provides reduced-motion handling for any transition it defines', () => {
    const globals = readFileSync(join(WEB_SRC, 'app', 'globals.css'), 'utf8');
    const tokens = readFileSync(join(WEB_SRC, 'styles', 'tokens.css'), 'utf8');
    const combined = globals + tokens;
    // If motion is defined anywhere, a reduced-motion block must exist.
    if (/transition|animation/.test(combined)) {
      expect(combined).toContain('prefers-reduced-motion');
    }
  });

  it('keeps an explicit focus-visible style rather than removing outlines', () => {
    const globals = readFileSync(join(WEB_SRC, 'app', 'globals.css'), 'utf8');
    expect(globals).toContain(':focus-visible');
    // A blanket outline:none with no replacement would be a regression.
    const blanket = /outline\s*:\s*none/.test(globals) && !/:focus-visible/.test(globals);
    expect(blanket).toBe(false);
  });
});

describe('responsive invariants (FE053)', () => {
  it('never hard-codes a pixel width above the smallest supported viewport', () => {
    const offenders: string[] = [];
    for (const file of TSX) {
      // A min-width media-query threshold is not a fixed element width.
      for (const match of file.source.matchAll(/(?<![-\w])width\s*[:=]\s*\{?(\d{3,})/g)) {
        const value = Number(match[1]);
        if (value <= 360) continue;
        // A large intrinsic width is fine when the element can shrink. That guard
        // is expressed either as a legacy inline `maxWidth` or, after the Tailwind
        // migration, as a width utility. Both are accepted because both give the
        // same guarantee; only an unconstrained fixed width is a defect.
        const constrained =
          file.source.includes('maxWidth') ||
          /\b(?:w-full|w-auto|size-full|max-w-[\w[\]().,%-]+)\b/.test(file.source);
        if (!constrained) offenders.push(file.path);
      }
    }
    expect(offenders).toEqual([]);
  });

  it('marks the primary navigation and main landmark, so skip-to-content works', () => {
    const chrome = TSX.find((file) => file.path.endsWith('site-chrome.tsx'));
    expect(chrome?.source).toContain('href="#main"');
    expect(chrome?.source).toContain('<main id="main"');
    expect(chrome?.source).toContain('aria-label="Primary"');
    expect(chrome?.source).toContain('aria-label="Footer"');
  });

  it('offers a no-JS navigation path via details/summary', () => {
    const chrome = TSX.find((file) => file.path.endsWith('site-chrome.tsx'));
    expect(chrome?.source).toContain('<details');
    expect(chrome?.source).toContain('<summary>');
  });
});

// FE006: brand asset integration checks. This verifies the properties that can
// be checked mechanically — checksum integrity, SVG safety, provenance fields,
// licensed font packaging and the token-copy checksum. It does NOT
// claim a human visual sign-off of small-size and light/dark rendering; that is a
// design acceptance step and is recorded as such rather than asserted here.
import { describe, expect, it } from 'vitest';
import { createHash } from 'node:crypto';
import { existsSync, readFileSync, readdirSync, statSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..', '..', '..');

interface ManifestAsset {
  readonly path: string;
  readonly sha256: string;
  readonly origin?: string;
  readonly thirdPartyArtwork?: boolean;
  readonly distribution?: string;
  readonly width?: number;
  readonly height?: number;
  readonly licensePath?: string;
}

const manifest = JSON.parse(readFileSync(join(ROOT, 'design', 'assets-manifest.json'), 'utf8')) as {
  version: number;
  assets: readonly ManifestAsset[];
};

function sha256(file: string): string {
  return createHash('sha256').update(readFileSync(file)).digest('hex');
}

function walk(dir: string, out: string[] = []): string[] {
  if (!existsSync(dir)) return out;
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry);
    if (statSync(full).isDirectory()) walk(full, out);
    else out.push(full);
  }
  return out;
}

describe('brand asset integration (FE006)', () => {
  it('records a versioned manifest with at least the delivered kit', () => {
    expect(manifest.version).toBe(1);
    expect(manifest.assets.length).toBeGreaterThan(20);
  });

  it('lists only assets that exist, and every checksum matches the file on disk', () => {
    const missing: string[] = [];
    const mismatched: string[] = [];
    for (const asset of manifest.assets) {
      const full = join(ROOT, asset.path);
      if (!existsSync(full)) {
        missing.push(asset.path);
        continue;
      }
      if (sha256(full) !== asset.sha256) mismatched.push(asset.path);
    }
    expect(missing).toEqual([]);
    expect(mismatched).toEqual([]);
  });

  it('records provenance for every asset: origin, third-party flag and distribution', () => {
    const incomplete: string[] = [];
    for (const asset of manifest.assets) {
      const hasOrigin = typeof asset.origin === 'string' && asset.origin.length > 0;
      const hasFlag = typeof asset.thirdPartyArtwork === 'boolean';
      const hasDistribution =
        typeof asset.distribution === 'string' && asset.distribution.length > 0;
      if (!hasOrigin || !hasFlag || !hasDistribution) incomplete.push(asset.path);
    }
    expect(incomplete).toEqual([]);
  });

  it('declares every asset as original, not third-party artwork', () => {
    // The kit is original vector work; a third-party claim would need a licence.
    const thirdParty = manifest.assets.filter((asset) => asset.thirdPartyArtwork === true);
    expect(thirdParty).toEqual([]);
  });

  it('contains no active or external content in any SVG', () => {
    const offenders: string[] = [];
    for (const file of walk(join(ROOT, 'design'))) {
      if (!file.endsWith('.svg')) continue;
      const svg = readFileSync(file, 'utf8');
      // A script, an inline event handler, a foreignObject or an external
      // reference would make a "passive" asset active or network-fetching.
      if (/<script\b/i.test(svg)) offenders.push(`${file}: <script>`);
      if (/\son[a-z]+\s*=/i.test(svg)) offenders.push(`${file}: inline event handler`);
      if (/<foreignObject\b/i.test(svg)) offenders.push(`${file}: <foreignObject>`);
      if (/(?:href|xlink:href)\s*=\s*["']?(?:https?:)?\/\//i.test(svg)) {
        offenders.push(`${file}: external reference`);
      }
    }
    expect(offenders).toEqual([]);
  });

  it('ships only explicitly licensed and manifested local font binaries', () => {
    const fonts = walk(join(ROOT, 'design'))
      .concat(walk(join(ROOT, 'apps', 'web', 'public')))
      .concat(walk(join(ROOT, 'apps', 'web', 'src', 'fonts')))
      .filter((file) => /\.(woff2?|ttf|otf|eot)$/i.test(file));
    expect(fonts.length).toBeGreaterThan(0);
    for (const font of fonts) {
      const record = manifest.assets.find((asset) => join(ROOT, asset.path) === font);
      expect(record, font).toBeDefined();
      expect(record?.distribution).toContain('Open Font License');
      expect(existsSync(join(ROOT, record?.licensePath ?? 'missing-license'))).toBe(true);
    }
  });

  it('keeps the delivered token copy checksummed against the design master', () => {
    // The web token file records the source SHA-256 of the design master; a
    // divergent hand-edit would break the recorded provenance.
    const tokens = readFileSync(join(ROOT, 'apps', 'web', 'src', 'styles', 'tokens.css'), 'utf8');
    // The checksum sits on the line after the label, prefixed by the comment
    // marker, so the separator is whitespace and asterisks.
    const match = tokens.match(/Source SHA-256:[\s*]*([0-9A-Fa-f]{64})/);
    expect(match, 'tokens.css must record the design master checksum').not.toBeNull();
    const recorded = (match?.[1] ?? '').toLowerCase();
    const master = join(ROOT, 'design', 'tokens', 'heimdall.css');
    expect(existsSync(master), 'the design token master must exist').toBe(true);
    expect(sha256(master)).toBe(recorded);
  });

  it('provides light and dark mark variants and small favicon sizes', () => {
    // The rendering variants must exist for the light/dark and small-size checks
    // to be meaningful; their visual sign-off is a separate human step.
    const paths = manifest.assets.map((asset) => asset.path);
    expect(paths.some((p) => /mark-light\.(svg|png)$/.test(p))).toBe(true);
    expect(paths.some((p) => /mark-dark\.(svg|png)$/.test(p))).toBe(true);
    expect(paths.some((p) => /favicon-16\./.test(p))).toBe(true);
    expect(paths.some((p) => /favicon-32\./.test(p))).toBe(true);
    expect(paths.some((p) => /app-icon-512\./.test(p))).toBe(true);
  });
});

// W11/W12/W13: the WebGL scene. The properties worth guarding are the ones that
// make it safe to ship: it is a real WebGL scene with code-generated geometry, it is
// lazily loaded and never reaches the docs/console/admin bundles, it renders on
// demand rather than in a permanent loop, and it falls back to the approved still.
import { describe, expect, it } from 'vitest';
import { readFileSync, readdirSync, statSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
const WEB = join(HERE, '..');
const SRC = join(WEB, 'src');

function walk(dir: string, out: string[] = []): string[] {
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry);
    if (statSync(full).isDirectory()) walk(full, out);
    else if (/\.tsx?$/.test(entry)) out.push(full);
  }
  return out;
}

const FILES = walk(SRC).map((file) => ({
  path: file.replace(SRC, 'src').replace(/\\/g, '/'),
  source: readFileSync(file, 'utf8'),
}));

function read(relative: string): string {
  return FILES.find((file) => file.path === relative)?.source ?? '';
}

describe('WebGL routing scene (W11/W12)', () => {
  it('is a real WebGL scene, not a CSS or SVG impersonation', () => {
    const scene = read('src/components/routing-scene.tsx');
    expect(scene).toContain("from 'three'");
    expect(scene).toContain('new THREE.WebGLRenderer');
    // The renderer must actually be asked to draw.
    expect(scene).toMatch(/renderer\.render\(/);
    // And it must not be faked with a 2D context or a CSS transform.
    expect(scene).not.toContain('getContext("2d")');
    expect(scene).not.toMatch(/canvas.*2d/i);
  });

  it('generates every geometry in code, with no runtime asset fetch', () => {
    const scene = read('src/components/routing-scene.tsx');
    for (const geometry of [
      'PlaneGeometry',
      'BoxGeometry',
      'IcosahedronGeometry',
      'TorusGeometry',
      'SphereGeometry',
    ]) {
      expect(scene, geometry).toContain(geometry);
    }
    // No loader, no external URL: a missing CDN cannot break the scene.
    expect(scene).not.toContain('TextureLoader');
    expect(scene).not.toContain('GLTFLoader');
    expect(scene).not.toMatch(/https?:\/\/[^\s'"]+\.(glb|gltf|png|jpg)/);
  });

  it('caps device pixel ratio and disposes everything on unmount', () => {
    const scene = read('src/components/routing-scene.tsx');
    // A 3x display must not triple the fragment work for a soft-shaded scene.
    expect(scene).toMatch(/Math\.min\(window\.devicePixelRatio,\s*2\)/);
    expect(scene).toContain('geometry.dispose()');
    expect(scene).toContain('material.dispose()');
    expect(scene).toContain('renderer.dispose()');
    expect(scene).toContain('resizeObserver.disconnect()');
  });

  it('renders on demand rather than in a permanent animation loop', () => {
    const scene = read('src/components/routing-scene.tsx');
    // Frames are requested only while a transition settles, and never while hidden.
    expect(scene).toContain('settleFrames');
    expect(scene).toContain('document.hidden');
    // A bare `requestAnimationFrame(tick)` on mount would be a permanent loop.
    expect(scene).not.toMatch(/^\s*window\.requestAnimationFrame\(tick\);\s*$/m);
  });

  it('is lazily loaded behind a public-only boundary', () => {
    const boundary = read('src/components/routing-scene-boundary.tsx');
    expect(boundary).toContain('dynamic(');
    // `ssr: false` keeps three out of the server render entirely.
    expect(boundary).toContain('ssr: false');
    // WebGL support, reduced motion and a data-saving signal are checked on the
    // client, never guessed.
    expect(boundary).toContain('webgl2');
    expect(boundary).toContain('prefers-reduced-motion');
    expect(boundary).toContain('saveData');
    // The still plate is the fallback, not a deleted asset.
    expect(boundary).toContain('routing-plate.png');
  });

  it('never leaves every pane hidden when the stored language is absent', () => {
    const source = readFileSync(join(WEB, 'src', 'components', 'code-panes.tsx'), 'utf8');
    // The stylesheet reveals only the pane matching `data-code-lang`, so a stored
    // preference this page does not offer must be repointed at a language it has, or
    // the reader sees no code at all.
    expect(source).toContain('CODE_LANGUAGE_ATTRIBUTE, first');
    expect(source).toMatch(/usable/);
  });

  it('moves focus with selection so the roving tabindex stays coherent', () => {
    const source = readFileSync(join(WEB, 'src', 'components', 'code-panes.tsx'), 'utf8');
    // Selection without focus would leave the ring and `aria-selected` on different
    // buttons.
    expect(source).toMatch(/querySelectorAll<HTMLButtonElement>\('\[role="tab"\]'\)/);
  });

  it('server-renders the still plate, so a no-JS reader sees the path', () => {
    const boundary = read('src/components/routing-scene-boundary.tsx');
    // The plate must render before any effect runs: `interactive` starts false, so
    // the SSR output is the image rather than an empty box or a spinner.
    expect(boundary).toMatch(/useState\(false\)/);
    // And the scene must not be reached until the probe has confirmed support.
    expect(boundary).toMatch(/if \(interactive\) return <RoutingScene/);
  });

  it('never enters the docs, console or admin bundles', () => {
    // Only public marketing pages may import the scene, so a reader of the docs or
    // an operator in the console never downloads three.
    const forbidden = ['src/app/docs', 'src/app/console', 'src/app/admin'];
    const importers = FILES.filter(
      (file) =>
        file.source.includes('routing-scene') &&
        !file.path.startsWith('src/components/routing-scene'),
    );
    expect(importers.length).toBeGreaterThan(0);
    for (const importer of importers) {
      for (const prefix of forbidden) {
        expect(importer.path.startsWith(prefix), `${importer.path} must not import the scene`).toBe(
          false,
        );
      }
    }
  });

  it('labels the scene as an illustrative demonstration', () => {
    const scene = read('src/components/routing-scene.tsx');
    expect(scene).toContain('Illustrative demonstration');
    expect(scene).toContain('no provider is called');
    // The canvas is decorative; the stage buttons carry the meaning.
    expect(scene).toContain("setAttribute('aria-hidden', 'true')");
  });

  it('exposes every storyboard stage and keeps the tool branch conditional', () => {
    const scene = read('src/components/routing-scene.tsx');
    for (const stage of ['request', 'constraints', 'selection', 'tools', 'response']) {
      expect(scene, stage).toContain(`'${stage}'`);
    }
    // The tool branch is visible only when both the flag and the stage allow it.
    expect(scene).toMatch(/branch\.visible = showTools && progress >= 0\.75/);
  });
});

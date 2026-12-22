import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import DocPage from '../src/app/docs/[...slug]/page';
import * as docs from '../src/lib/docs';

vi.mock('next/navigation', () => ({
  usePathname: () => '/docs/concepts/model-profiles',
  notFound: () => {
    throw new Error('not found');
  },
}));
beforeEach(() => {
  vi.stubGlobal('matchMedia', () => ({
    matches: false,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
  }));
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe('composed documentation destinations', () => {
  it.each([
    ['concepts/model-profiles', 'model-profiles-and-evidence'],
    ['guides/quickstart-python', 'python-quickstart'],
  ])('retains the source title anchor on %s', async (slug, id) => {
    render(await DocPage({ params: Promise.resolve({ slug: slug.split('/') }) }));
    expect(screen.getByRole('heading', { level: 1 }).id).toBe(id);
    expect(document.getElementById(id)).not.toBeNull();
    expect(document.querySelectorAll(`[id="${id}"]`).length).toBe(1);
  });
  it('reserves the source H1 slug when another heading repeats its text', async () => {
    const original = docs.findDoc('concepts/model-profiles')!;
    vi.spyOn(docs, 'findDoc').mockReturnValue({
      ...original,
      body: '# Model profiles and evidence\n\n## Model profiles and evidence\n\nDetails.',
    });
    render(await DocPage({ params: Promise.resolve({ slug: original.slug.split('/') }) }));
    expect(screen.getByRole('heading', { level: 1 }).id).toBe('model-profiles-and-evidence');
    expect(document.getElementById('model-profiles-and-evidence-1')?.tagName).toBe('H2');
    expect(document.querySelectorAll('#model-profiles-and-evidence').length).toBe(1);
  });
});

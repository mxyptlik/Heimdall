import { describe, expect, it } from 'vitest';
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join, relative } from 'node:path';
import robots from '../src/app/robots';
import sitemap, { PUBLIC_PAGES } from '../src/app/sitemap';
import { loadDocs } from '../src/lib/docs';
// @ts-expect-error The settings file is plain JavaScript.
import config from '../next.config.mjs';

const nextConfig = config as {
  redirects: () => Promise<readonly { source: string; destination: string }[]>;
};
const SRC = join(__dirname, '..', 'src');

function files(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    return statSync(path).isDirectory() ? files(path) : [path];
  });
}

const all = files(SRC).filter((path) => /\.tsx?$/.test(path));
const pages = all
  .filter((path) => path.endsWith('page.tsx'))
  .map((path) => `/${relative(join(SRC, 'app'), path).replace(/\\/g, '/')}`)
  .map((path) => path.replace(/\/?page\.tsx$/, '') || '/');
const docs = loadDocs().map((doc) => `/docs/${doc.slug}`);
const OLD = /^\/(console|admin|signin|signup|platform-access)(\/|$)/;

/** Files made for the first gateway. Their pages are switched off. */
const oldFile = (path: string) =>
  /app.(console|admin|signin|signup|platform-access)|components.(auth-|console-)|lib.(console-|operator-|return-to)/.test(
    path,
  );

function links(path: string): string[] {
  const source = readFileSync(path, 'utf8');
  return [...source.matchAll(/href(?:=|: )["'](\/[^"'#?]*)/g)].map((found) => found[1]!);
}

describe('links between pages', () => {
  it('lead to a page that exists and is switched on', () => {
    const bad: string[] = [];
    for (const path of all.filter((each) => !oldFile(each)))
      for (const link of links(path)) {
        const exists =
          pages.includes(link) || docs.includes(link) || PUBLIC_PAGES.some((p) => p === link);
        if ((!exists && !link.startsWith('/auth/')) || OLD.test(link))
          bad.push(`${relative(SRC, path)}: ${link}`);
      }
    expect(bad).toEqual([]);
  });

  it('send the old pages to the workspaces', async () => {
    const redirects = await nextConfig.redirects();
    expect(redirects.map((each) => each.source)).toEqual(
      expect.arrayContaining(['/console/:path*', '/admin/:path*', '/signin', '/signup']),
    );
    expect(new Set(redirects.map((each) => each.destination))).toEqual(new Set(['/workspaces']));
  });
});

describe('search engines', () => {
  it('get every public page, with full addresses, and no private one', () => {
    const urls = sitemap().map((each) => new URL(each.url).pathname);
    expect(urls).toEqual(expect.arrayContaining([...PUBLIC_PAGES, ...docs]));
    expect(urls.filter((url) => OLD.test(url) || url.startsWith('/workspaces'))).toEqual([]);
    for (const page of PUBLIC_PAGES.filter((each) => !each.startsWith('/legal')))
      expect(pages, page).toContain(page);
    expect(robots().sitemap).toMatch(/^https?:\/\/.+\/sitemap\.xml$/);
  });
});

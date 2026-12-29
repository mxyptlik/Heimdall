import type { MetadataRoute } from 'next';
import { loadDocs } from '@/lib/docs';
import { SITE_URL } from '@/lib/site-links';

/** Every public page. */
export const PUBLIC_PAGES = [
  '/',
  '/product',
  '/models',
  '/setup',
  '/self-host',
  '/docs',
  '/docs/reference',
  '/trust',
  '/support',
  '/status',
  '/changelog',
  '/legal/privacy',
  '/legal/terms',
] as const;

export default function sitemap(): MetadataRoute.Sitemap {
  return [
    ...PUBLIC_PAGES.map((path) => ({ url: `${SITE_URL}${path}` })),
    ...loadDocs().map((doc) => ({
      url: `${SITE_URL}/docs/${doc.slug}`,
      lastModified: doc.updated,
    })),
  ];
}

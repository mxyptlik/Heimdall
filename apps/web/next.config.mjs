/**
 * Next.js configuration for the Heimdall web surface (FE009/FE060).
 *
 * FE009 acceptance requires that the client bundle contain no server secret
 * variables or gateway imports. Only variables prefixed `NEXT_PUBLIC_` can
 * reach the browser; nothing here reads a gateway provider credential.
 * Environment variable names that must never be exposed are documented in
 * `docs/frontend/README.md`; the boundary test in `test/boundaries.test.ts`
 * fails the build if a server-only name is referenced with a public prefix.
 *
 * FE060 adds the response hardening below. The Content-Security-Policy is strict
 * where it protects the origin (`frame-ancestors`, `object-src`, `base-uri`,
 * `form-action`, `connect-src`) and permits inline script/style because the
 * static site relies on Next.js's hydration bootstrap. Tightening `script-src`
 * to a nonce would force every static page to render dynamically, which trades a
 * real caching benefit for a marginal gain here; the limitation is recorded in
 * `docs/frontend/deployment-runbook.md` rather than hidden.
 *
 * @type {import('next').NextConfig}
 */

// The Python API, which serves the /workspaces pages and Google sign-in.
const api = process.env['HEIMDALL_API_URL'] ?? 'http://127.0.0.1:8080';
// Addresses of pages that are gone. Bookmarks still lead somewhere useful.
const OLD_PAGES = ['/console/:path*', '/admin/:path*', '/platform-access', '/signin', '/signup'];

function contentSecurityPolicy() {
  return [
    "default-src 'self'",
    // Next.js hydration needs an inline bootstrap; see the note above.
    "script-src 'self' 'unsafe-inline'",
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data:",
    "font-src 'self'",
    "connect-src 'self'",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
    'upgrade-insecure-requests',
  ].join('; ');
}

const nextConfig = {
  // An isolated build directory lets QA leave the user's development server intact.
  distDir: process.env['HEIMDALL_WEB_BUILD_DIR'] ?? '.next',
  reactStrictMode: true,
  poweredByHeader: false,
  async redirects() {
    return OLD_PAGES.map((source) => ({ source, destination: '/workspaces', permanent: false }));
  },
  // The browser reaches these parts of the API through this site, so that the sign-in cookie
  // belongs to it and scripts cannot read it.
  async rewrites() {
    return [
      {
        source: '/auth/:path*',
        destination: `${new URL(api).origin}/auth/:path*`,
      },
      {
        // The public list of models, which the model picker reads a page at a time.
        source: '/v1/catalog',
        destination: `${new URL(api).origin}/v1/catalog`,
      },
      {
        // The models only this workspace's own connections offer, for its model pickers.
        source: '/v1/workspaces/:workspace/models',
        destination: `${new URL(api).origin}/v1/workspaces/:workspace/models`,
      },
      {
        // The list of requests as a file, which the browser saves by itself.
        source: '/v1/workspaces/:workspace/requests/csv',
        destination: `${new URL(api).origin}/v1/workspaces/:workspace/requests/csv`,
      },
    ];
  },
  async headers() {
    return [
      {
        source: '/:path*',
        headers: [
          { key: 'Content-Security-Policy', value: contentSecurityPolicy() },
          { key: 'X-Content-Type-Options', value: 'nosniff' },
          { key: 'Referrer-Policy', value: 'strict-origin-when-cross-origin' },
          { key: 'X-Frame-Options', value: 'DENY' },
          {
            key: 'Permissions-Policy',
            value: 'camera=(), microphone=(), geolocation=(), payment=()',
          },
          { key: 'Cross-Origin-Opener-Policy', value: 'same-origin' },
          { key: 'Strict-Transport-Security', value: 'max-age=31536000; includeSubDomains' },
        ],
      },
    ];
  },
};

export default nextConfig;

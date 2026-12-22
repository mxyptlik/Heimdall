/**
 * Outbound links used by the public surface and the documentation.
 *
 * `PLACEHOLDER_*` values are deliberate stand-ins for destinations that will be
 * confirmed later. Every one of them is collected here so they can be replaced in
 * a single file rather than hunted across pages; search for `PLACEHOLDER_` to find
 * them all.
 */

/** Marketing/pricing entry point. */
export const PLACEHOLDER_PRICING_URL = 'https://heimdall.example.com/pricing';

/** SDK documentation landing on the published docs site. */
export const PLACEHOLDER_SDK_DOCS_URL = 'https://heimdall.example.com/docs/sdk';

/** Python package page. */
export const PLACEHOLDER_PYPI_URL = 'https://pypi.org/project/heimdall-sdk/';

/** TypeScript package page. */
export const PLACEHOLDER_NPM_URL = 'https://www.npmjs.com/package/@heimdall/sdk';

/** Status page for the hosted service. */
export const PLACEHOLDER_STATUS_URL = 'https://status.heimdall.example.com';

/** Support inbox for account-level help. */
export const PLACEHOLDER_SUPPORT_EMAIL = 'support@heimdall.example.com';

/** Install commands as published. */
export const SDK_INSTALL = {
  python: 'pip install heimdall-sdk',
  typescript: 'npm install @heimdall/sdk',
} as const;

/** The product version shown in the footer. */
export const APP_VERSION = 'v1.4.0';

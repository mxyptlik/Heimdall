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

/** Status page for the hosted service. */
export const PLACEHOLDER_STATUS_URL = 'https://status.heimdall.example.com';

/** Support inbox for account-level help. */
export const PLACEHOLDER_SUPPORT_EMAIL = 'support@heimdall.example.com';

/** The official clients Heimdall is used with. */
export const SDK_INSTALL = {
  python: 'pip install openai',
  typescript: 'npm install openai',
} as const;

/** The product version shown in the footer. */
export const APP_VERSION = 'v1.4.0';

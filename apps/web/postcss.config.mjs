/**
 * PostCSS integration for Tailwind CSS v4 (W04).
 *
 * Tailwind v4 uses the `@tailwindcss/postcss` plugin rather than the v3
 * `tailwindcss` plugin, and its configuration is CSS-first (`@theme` inside the
 * stylesheet) rather than a JavaScript config file. No second app was scaffolded:
 * this config applies to the existing Next application only.
 *
 * @type {import('postcss-load-config').Config}
 */
const config = {
  plugins: {
    '@tailwindcss/postcss': {},
  },
};

export default config;

import type { Metadata, Viewport } from 'next';
import localFont from 'next/font/local';
import { CODE_LANGUAGE_INIT_SCRIPT } from '@/lib/code-language';
import { SITE_URL } from '@/lib/site-links';
import { THEME_INIT_SCRIPT } from '@/lib/theme';
import './globals.css';

const displayFont = localFont({
  src: '../fonts/PlayfairDisplay.ttf',
  variable: '--font-display-local',
  weight: '400 900',
  display: 'swap',
});
const bodyFont = localFont({
  src: [
    { path: '../fonts/Biryani-Regular.ttf', weight: '400', style: 'normal' },
    { path: '../fonts/Biryani-SemiBold.ttf', weight: '600', style: 'normal' },
  ],
  variable: '--font-body-local',
  display: 'swap',
});

export const metadata: Metadata = {
  title: {
    default: 'Heimdall — the right model for the work',
    template: '%s · Heimdall',
  },
  description:
    'Heimdall sits between your AI agent and the models. It picks the best value model for the work, inside your rules, and shows you why.',
  applicationName: 'Heimdall',
  metadataBase: new URL(SITE_URL),
  icons: {
    icon: [
      { url: '/brand/favicon.svg', type: 'image/svg+xml' },
      { url: '/brand/favicon-32.png', sizes: '32x32', type: 'image/png' },
      { url: '/brand/favicon-16.png', sizes: '16x16', type: 'image/png' },
    ],
    apple: [{ url: '/brand/app-icon-180.png', sizes: '180x180' }],
  },
  openGraph: {
    title: 'Heimdall — the right model for the work',
    description:
      'It sits between your AI agent and the models, and picks the best value one for the work, inside your rules.',
    images: ['/social/site-og.png'],
    type: 'website',
  },
};

export const viewport: Viewport = {
  themeColor: [
    { media: '(prefers-color-scheme: light)', color: '#f6f4f0' },
    { media: '(prefers-color-scheme: dark)', color: '#1c1917' },
  ],
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html
      lang="en"
      className={`${displayFont.variable} ${bodyFont.variable}`}
      // The two scripts below set attributes here before React starts.
      suppressHydrationWarning
    >
      <head>
        {/*
          Applies the reader's stored code-language preference before the first
          paint, so a TypeScript reader never sees the Python pane flash. Kept
          inline and tiny on purpose: it must run before any bundle loads, and it
          reads exactly one preference key. A blocked localStorage leaves the SSR
          default in place.
        */}
        <script dangerouslySetInnerHTML={{ __html: CODE_LANGUAGE_INIT_SCRIPT }} />
        <script dangerouslySetInnerHTML={{ __html: THEME_INIT_SCRIPT }} />
      </head>
      <body>{children}</body>
    </html>
  );
}

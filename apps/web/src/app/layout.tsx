import type { Metadata, Viewport } from 'next';
import localFont from 'next/font/local';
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
    'Heimdall is a model-routing gateway for coding-agent, chat and RAG workloads. It selects the model and tools under your policy; your application keeps control.',
  applicationName: 'Heimdall',
  metadataBase: new URL('https://heimdall.local'),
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
      'A model-routing gateway for coding-agent, chat and RAG workloads, with policy-aware model and tool selection.',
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
    <html lang="en" className={`${displayFont.variable} ${bodyFont.variable}`}>
      <body>{children}</body>
    </html>
  );
}

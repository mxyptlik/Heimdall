'use client';
import { PageRecovery } from '@/components/page-recovery';
import './globals.css';

export default function GlobalError(props: {
  error: Error & { digest?: string };
  retry: () => void;
}) {
  return (
    <html lang="en">
      <body>
        <PageRecovery {...props} />
      </body>
    </html>
  );
}

'use client';
import { PageRecovery } from '@/components/page-recovery';

export default function ErrorPage(props: {
  error: Error & { digest?: string };
  retry: () => void;
}) {
  return <PageRecovery {...props} />;
}

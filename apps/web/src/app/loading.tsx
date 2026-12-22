import { BrandMark } from '@/components/brand';

export default function Loading() {
  return (
    <main id="main" className="heimdall-shell heimdall-system-state" aria-busy="true">
      <BrandMark />
      <p role="status">Loading your page…</p>
    </main>
  );
}

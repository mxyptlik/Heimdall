import Link from 'next/link';

/**
 * Theme-aware brand mark (FE009/FE006 integration).
 *
 * The optical H shares the exported vector geometry. currentColor follows the
 * explicitly selected theme as well as the system fallback; local serif type
 * supplies the wordmark. The link text gives its accessible name.
 */
export function BrandMark() {
  return (
    <Link className="heimdall-brand" href="/">
      <svg viewBox="0 0 32 32" width={28} height={28} fill="none" aria-hidden="true">
        <path d="M5 5v22M27 5v22M5 16h22" stroke="currentColor" strokeWidth="2.5" />
        <circle cx="16" cy="16" r="5" stroke="currentColor" strokeWidth="2.5" />
      </svg>
      <span>Heimdall</span>
    </Link>
  );
}

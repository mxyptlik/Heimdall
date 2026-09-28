/** Same-site destinations only. Reject browser-normalized alternate authorities. */
export function safeReturnTo(value: unknown): string {
  if (
    typeof value !== 'string' ||
    value.length > 2048 ||
    !value.startsWith('/') ||
    value.startsWith('//') ||
    /[\u0000-\u0020\u007f\\]/u.test(value)
  )
    return '/console';
  try {
    const url = new URL(value, 'https://heimdall.invalid');
    return url.origin === 'https://heimdall.invalid'
      ? url.pathname + url.search + url.hash
      : '/console';
  } catch {
    return '/console';
  }
}

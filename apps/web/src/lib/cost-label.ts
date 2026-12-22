/** Preserve the ledger's exact decimal strings; no implicit major-unit conversion. */
export function costMinorLabel(amount: string | null, currency: string | null): string {
  if (amount === null) return 'unknown';
  return `${amount} ${currency ?? 'currency unspecified'} minor units`;
}

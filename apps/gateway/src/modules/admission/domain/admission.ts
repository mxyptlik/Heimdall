// Admission domain (FE071). Admission is decided at verified Heimdall bootstrap,
// so a user created directly in the identity provider cannot bypass it. Default
// is invite-only. Email comparison is conservative: trimmed and case-folded for
// the allowlist, but dots and plus suffixes are never stripped, because those are
// distinct addresses at most providers.
export type AdmissionMode = 'invite-only' | 'open';

export interface AdmissionDecision {
  readonly admitted: boolean;
  readonly reason: string;
  readonly mode: AdmissionMode;
}

/** Normalise an address for allowlist comparison only. Never destructive. */
export function normalizeEmailForComparison(email: string): string {
  return email.trim().toLowerCase();
}

/**
 * Decide admission. Open mode admits any verified address; invite-only admits an
 * allowlisted address. Verification is required in both modes — an unverified
 * address is never admitted, and the reason says which rule applied.
 */
export function decideAdmission(input: {
  email: string;
  verified: boolean;
  mode: AdmissionMode;
  allowlist: readonly string[];
}): AdmissionDecision {
  const normalized = normalizeEmailForComparison(input.email);
  if (normalized.length === 0 || !normalized.includes('@')) {
    return { admitted: false, reason: 'a valid email is required', mode: input.mode };
  }
  if (!input.verified) {
    // The IdP, not the email match, is what proves control of the address.
    return { admitted: false, reason: 'the email address is not verified', mode: input.mode };
  }
  if (input.mode === 'open') {
    return { admitted: true, reason: 'open registration is enabled', mode: input.mode };
  }
  const allowed = input.allowlist.some(
    (entry) => normalizeEmailForComparison(entry) === normalized,
  );
  return allowed
    ? { admitted: true, reason: 'address is on the invite allowlist', mode: input.mode }
    : {
        admitted: false,
        reason: 'registration is invite-only and this address is not on the allowlist',
        mode: input.mode,
      };
}

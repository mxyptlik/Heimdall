// Public model projection (FE020). A read-only, tenant-safe view over the active
// catalog snapshot: no private endpoints/configs/credentials, no other tenant's
// policy, and unknown facts stay unknown. Pure so the same snapshot always
// produces the same view.
import type {
  CandidateProfile,
  CapabilityState,
  EvidenceKind,
  PolicyRule,
} from '@heimdall/contracts';

export type EvidenceStatusKind = EvidenceKind | 'unknown';

export interface ModelProjection {
  readonly candidateId: string;
  readonly displayName: string;
  readonly modelRef: string | null;
  readonly provider: string | null;
  readonly revision: string | null;
  readonly availability: 'available' | 'unavailable' | 'unknown';
  readonly unavailableReasons: readonly string[];
  readonly modalities: Readonly<Record<string, CapabilityState>>;
  readonly contextTokens: number | null;
  readonly price: {
    readonly currency: string;
    readonly unit: string;
    readonly inputPerMillion: string | null;
    readonly outputPerMillion: string | null;
    readonly effectiveAt: string | null;
    readonly evidence: EvidenceStatusKind;
  } | null;
  readonly evidenceStatus: {
    readonly kinds: readonly EvidenceStatusKind[];
    readonly observedAt: string | null;
    readonly stale: boolean;
    readonly unresolvedAlias: boolean;
  };
}

export interface ModelEvidence {
  readonly observedAtMs?: number;
  readonly maxAgeMs?: number;
}

export interface ModelProjectionInputs {
  readonly record: CandidateProfile;
  readonly policy: PolicyRule;
  readonly nowMs: number;
  /** Optional freshness inputs; absent means not stale, never a fabricated date. */
  readonly evidence?: ModelEvidence;
}

const MODALITY_KEYS = ['text', 'image', 'audio', 'video', 'file', 'mixed'] as const;

function availabilityFor(
  record: CandidateProfile,
  policy: PolicyRule,
): { availability: ModelProjection['availability']; reasons: string[] } {
  const reasons: string[] = [];
  if (policy.allowlist.length > 0 && !policy.allowlist.includes(record.candidateId)) {
    reasons.push('not_in_policy_allowlist');
  }
  if ((policy.deniedCandidates ?? []).includes(record.candidateId)) {
    reasons.push('denied_by_policy');
  }
  if (reasons.length > 0) return { availability: 'unavailable', reasons };
  if (record.fixture === true) return { availability: 'unknown', reasons: ['fixture_record'] };
  return { availability: 'available', reasons: [] };
}

/**
 * A declared capability is never presented as a measured result: an explicit
 * support state is `verified`/`unsupported`/`unknown` from the record, and the
 * evidence block carries the provenance kinds separately.
 */
function modalityMap(record: CandidateProfile): Record<string, CapabilityState> {
  const out: Record<string, CapabilityState> = {};
  for (const key of MODALITY_KEYS) out[key] = record.modalities[key];
  return out;
}

function evidenceKinds(record: CandidateProfile): EvidenceStatusKind[] {
  const kinds = [...new Set(record.evidence.map((e) => e.kind))].sort();
  return kinds.length > 0 ? kinds : ['unknown'];
}

function latestObservedAtMs(record: CandidateProfile): number | null {
  let latest: number | null = null;
  for (const item of record.evidence) {
    const parsed = Date.parse(item.observedAt);
    if (Number.isNaN(parsed)) continue;
    if (latest === null || parsed > latest) latest = parsed;
  }
  return latest;
}

/** Build a single tenant-safe projection. Never throws; unknowns stay unknown. */
export function projectModel(inputs: ModelProjectionInputs): ModelProjection {
  const { record, policy, nowMs } = inputs;
  const { availability, reasons } = availabilityFor(record, policy);
  const input = record.prices.input;
  const output = record.prices.output;
  const observedAtMs = latestObservedAtMs(record);
  const stale =
    inputs.evidence?.maxAgeMs !== undefined &&
    observedAtMs !== null &&
    nowMs - observedAtMs > inputs.evidence.maxAgeMs;
  return {
    candidateId: record.candidateId,
    displayName: record.model.model,
    modelRef: record.model.model,
    provider: record.providerFamily,
    revision: record.revision,
    availability,
    unavailableReasons: reasons,
    modalities: modalityMap(record),
    contextTokens: record.capacity.safeInputTokens,
    price: {
      currency: input.currency,
      unit: 'per_million_tokens',
      inputPerMillion: String(input.perMillionUnits),
      outputPerMillion: String(output.perMillionUnits),
      effectiveAt: record.prices.effectiveAt,
      evidence: 'declared',
    },
    evidenceStatus: {
      kinds: evidenceKinds(record),
      observedAt: observedAtMs === null ? null : new Date(observedAtMs).toISOString(),
      stale: Boolean(stale),
      unresolvedAlias: record.model.unresolvedAlias === true,
    },
  };
}

export interface ModelQuery {
  readonly search?: string;
  readonly availability?: ModelProjection['availability'];
  readonly modality?: string;
  readonly provider?: string;
  readonly minContextTokens?: number;
  readonly cursor?: string;
  readonly limit?: number;
}

export interface ModelPage {
  readonly models: ModelProjection[];
  readonly nextCursor: string | null;
  readonly total: number;
}

/**
 * Filter and paginate projections. Filtering is allow-listed: only documented
 * fields are honoured, and an unknown modality value matches nothing rather
 * than silently widening the result.
 */
export function queryModels(projections: readonly ModelProjection[], query: ModelQuery): ModelPage {
  const limit = Math.min(100, Math.max(1, Math.floor(query.limit ?? 50)));
  const filtered = projections
    .filter((model) => {
      if (query.availability !== undefined && model.availability !== query.availability) {
        return false;
      }
      if (query.modality !== undefined) {
        if (!MODALITY_KEYS.includes(query.modality as (typeof MODALITY_KEYS)[number])) return false;
        if (model.modalities[query.modality] !== 'verified') return false;
      }
      if (query.provider !== undefined && model.provider !== query.provider) return false;
      if (
        query.minContextTokens !== undefined &&
        (model.contextTokens === null || model.contextTokens < query.minContextTokens)
      ) {
        return false;
      }
      if (query.search !== undefined) {
        const needle = query.search.trim().toLowerCase();
        if (
          needle.length > 0 &&
          !model.displayName.toLowerCase().includes(needle) &&
          !model.candidateId.toLowerCase().includes(needle)
        ) {
          return false;
        }
      }
      return true;
    })
    .slice()
    .sort((a, b) => (a.candidateId < b.candidateId ? -1 : a.candidateId > b.candidateId ? 1 : 0));
  const cursor = query.cursor;
  const start = cursor === undefined ? 0 : filtered.findIndex((m) => m.candidateId > cursor);
  const page = start === -1 ? [] : filtered.slice(start, start + limit);
  const hasMore = start !== -1 && start + limit < filtered.length;
  const last = page[page.length - 1];
  return {
    models: page,
    nextCursor: hasMore && last !== undefined ? last.candidateId : null,
    total: filtered.length,
  };
}

export function toModelViewList(
  projections: readonly ModelProjection[],
  query: ModelQuery,
  catalogStatus: 'live' | 'stale' | 'unavailable' | 'fixture',
  revision: string | null,
) {
  const page = queryModels(projections, query);
  return {
    models: page.models,
    revision,
    catalogStatus,
    nextCursor: page.nextCursor,
    total: page.total,
  };
}

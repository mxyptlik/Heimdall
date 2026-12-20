// Real profile ingestion from OpenRouter (T032, repaired by CAT-02 on 2026-12-20).
//
// Maps OpenRouter's public model metadata onto CandidateProfile without inventing
// facts: prices are converted from per-token to per-million exactly, capabilities
// come from the model's declared `supported_parameters` and input modalities,
// capacity comes from the serving limits, and anything OpenRouter does not state
// is either left `unknown` or the model is rejected with a reason. Selection is an
// explicit include list (the reviewed shortlist), never "the first N models".
// Staging is separate from publication; a dry run touches nothing.
//
// Defects this replaces (see output/pdf/heimdall-model-catalog-source-of-truth.pdf,
// page 6): per-token prices copied as per-million, tools/structured output always
// "verified", an invented 64k context, IDs truncated to 20 characters, the model
// creator treated as the serving provider, and a fabricated local candidate.

import { createHash } from 'node:crypto';
import {
  validatorFor,
  type CandidateProfile,
  type EvidenceRecord,
  type RevisionId,
} from '@heimdall/contracts';
import type { CatalogStore } from './publish.js';

/** The OpenRouter `/api/v1/models` fields this mapper reads. Everything else is ignored. */
export interface OpenRouterModel {
  readonly id: string;
  readonly name?: string;
  readonly canonical_slug?: string;
  readonly pricing?: {
    readonly prompt?: string;
    readonly completion?: string;
    readonly input_cache_read?: string;
    readonly request?: string;
    /** Long-prompt price tiers. Their presence caps safe input below the first threshold. */
    readonly overrides?: readonly { readonly min_prompt_tokens?: number }[];
  };
  readonly context_length?: number | null;
  readonly architecture?: {
    readonly modality?: string;
    readonly input_modalities?: readonly string[];
    readonly output_modalities?: readonly string[];
  };
  readonly supported_parameters?: readonly string[];
  readonly top_provider?: {
    readonly context_length?: number | null;
    readonly max_completion_tokens?: number | null;
  };
  readonly expiration_date?: string | null;
}

/** OpenRouter is the serving provider for every candidate this importer produces. */
export const OPENROUTER_PROVIDER = 'openrouter';
/**
 * OpenRouter does not disclose a processing region per request, so candidates carry
 * this single explicit region. A policy must list it to allow OpenRouter serving;
 * region-restricted tenants therefore cannot use these candidates by accident.
 */
export const OPENROUTER_REGION = 'openrouter-unspecified';
/** Price evidence lifetime. A catalog not re-synced within it stops serving (evidence_stale). */
export const PRICE_EVIDENCE_TTL_DAYS = 30;
/** Output ceiling used for the safe-capacity split; documented mapping policy, not a model fact. */
export const MAX_SAFE_OUTPUT_TOKENS = 65536;

export type MapOutcome =
  | { readonly ok: true; readonly profile: CandidateProfile }
  | { readonly ok: false; readonly reason: string };

export interface IngestResult {
  readonly profiles: CandidateProfile[];
  /** Included models that exist but could not be mapped honestly, with the reason. */
  readonly rejected: { readonly id: string; readonly reason: string }[];
  /** Included model IDs that OpenRouter did not list. */
  readonly missing: string[];
  readonly sourceVersion: string;
  readonly revision: RevisionId;
  readonly diff: string;
  readonly dryRun: boolean;
}

function hashOf(value: unknown): string {
  return createHash('sha256').update(JSON.stringify(value)).digest('hex').slice(0, 16);
}

const DECIMAL = /^(\d+)(?:\.(\d+))?$/;
const MAX_FRACTION_DIGITS = 9;

/**
 * Convert an OpenRouter per-token price string to an exact per-million decimal.
 * Rounds UP past nine fraction digits (the contract's precision) so a price is never
 * understated. Negative, malformed or missing values return undefined: a missing
 * price is unpriceable, never free.
 */
export function perTokenToPerMillion(perToken: string | undefined): string | undefined {
  if (perToken === undefined) return undefined;
  const match = DECIMAL.exec(perToken.trim());
  if (!match) return undefined;
  const whole = match[1] ?? '0';
  const fraction = match[2] ?? '';
  // Shift the decimal point six places right.
  const padded = fraction.padEnd(6, '0');
  let integerPart = (whole + padded.slice(0, 6)).replace(/^0+(?=\d)/, '');
  let fractionPart = padded.slice(6);
  if (fractionPart.length > MAX_FRACTION_DIGITS) {
    const kept = fractionPart.slice(0, MAX_FRACTION_DIGITS);
    const dropped = fractionPart.slice(MAX_FRACTION_DIGITS);
    fractionPart = kept;
    if (/[1-9]/.test(dropped)) {
      // Round up the last kept digit, carrying into the integer part when needed.
      const scaled = BigInt(integerPart + kept) + 1n;
      const text = scaled.toString().padStart(MAX_FRACTION_DIGITS + 1, '0');
      integerPart = text.slice(0, text.length - MAX_FRACTION_DIGITS);
      fractionPart = text.slice(text.length - MAX_FRACTION_DIGITS);
    }
  }
  fractionPart = fractionPart.replace(/0+$/, '');
  if (integerPart.length > 18) return undefined;
  return fractionPart.length > 0 ? `${integerPart}.${fractionPart}` : integerPart;
}

/**
 * Stable, collision-resistant candidate ID: the full sanitized OpenRouter ID plus a
 * short hash of the exact original, so `a/b-c` and `a/b_c` never merge and long IDs
 * are never silently truncated into each other.
 */
export function candidateIdFor(openRouterId: string): string {
  const sanitized = openRouterId.replace(/[^A-Za-z0-9]+/g, '_').replace(/^_+|_+$/g, '');
  const digest = createHash('sha256').update(openRouterId).digest('hex').slice(0, 8);
  const body = `or_${sanitized}`.slice(0, 96 - digest.length - 1);
  return `cand_${body}_${digest}`;
}

function capability(params: readonly string[] | undefined, ...names: string[]) {
  if (params === undefined) return 'unknown' as const;
  return names.some((name) => params.includes(name))
    ? ('verified' as const)
    : ('unsupported' as const);
}

function mapModalities(model: OpenRouterModel): CandidateProfile['modalities'] {
  const inputs = model.architecture?.input_modalities;
  if (inputs === undefined) {
    return {
      text: 'unknown',
      image: 'unknown',
      audio: 'unknown',
      video: 'unknown',
      file: 'unknown',
      mixed: 'unknown',
    };
  }
  const state = (name: string) =>
    inputs.includes(name) ? ('verified' as const) : ('unsupported' as const);
  return {
    text: state('text'),
    image: state('image'),
    audio: state('audio'),
    video: state('video'),
    file: state('file'),
    // Combinations are not declared separately; mixed support stays unproven.
    mixed: 'unknown',
  };
}

function positiveInt(value: number | null | undefined): number | undefined {
  return typeof value === 'number' && Number.isInteger(value) && value > 0 ? value : undefined;
}

/** Safe capacity from serving limits, or a reason it cannot be stated without guessing. */
function mapCapacity(
  model: OpenRouterModel,
): { ok: true; value: CandidateProfile['capacity'] } | { ok: false; reason: string } {
  const context =
    positiveInt(model.top_provider?.context_length) ?? positiveInt(model.context_length);
  const maxCompletion = positiveInt(model.top_provider?.max_completion_tokens);
  if (context === undefined) return { ok: false, reason: 'context length not stated' };
  if (maxCompletion === undefined) {
    return { ok: false, reason: 'max completion tokens not stated' };
  }
  const safeOutputTokens = Math.min(maxCompletion, MAX_SAFE_OUTPUT_TOKENS, Math.floor(context / 2));
  let safeInputTokens = context - safeOutputTokens;
  // Long-prompt price tiers: stay below the first threshold so the base price is
  // the price actually charged for every request this candidate admits.
  const thresholds = (model.pricing?.overrides ?? [])
    .map((tier) => positiveInt(tier.min_prompt_tokens))
    .filter((value): value is number => value !== undefined);
  if (thresholds.length > 0) {
    safeInputTokens = Math.min(safeInputTokens, Math.min(...thresholds) - 1);
  }
  const outputReserveTokens = Math.min(8192, Math.floor(safeOutputTokens / 8));
  return { ok: true, value: { safeInputTokens, safeOutputTokens, outputReserveTokens } };
}

function addDays(iso: string, days: number): string {
  return new Date(Date.parse(iso) + days * 86_400_000).toISOString();
}

/** Map one OpenRouter model, or explain why it cannot be mapped honestly. */
export function explainOpenRouterMapping(model: OpenRouterModel, observedAt: string): MapOutcome {
  if (!model.id || typeof model.id !== 'string') return { ok: false, reason: 'missing id' };
  if (Number.isNaN(Date.parse(observedAt))) return { ok: false, reason: 'invalid observedAt' };
  const input = perTokenToPerMillion(model.pricing?.prompt);
  const output = perTokenToPerMillion(model.pricing?.completion);
  if (input === undefined || output === undefined) {
    return { ok: false, reason: 'input or output price missing or not a non-negative decimal' };
  }
  const cachedInput = perTokenToPerMillion(model.pricing?.input_cache_read);
  const capacity = mapCapacity(model);
  if (!capacity.ok) return { ok: false, reason: capacity.reason };

  const params = model.supported_parameters;
  const modalities = mapModalities(model);
  const priceExpiry = addDays(observedAt, PRICE_EVIDENCE_TTL_DAYS);
  const expiry =
    model.expiration_date && !Number.isNaN(Date.parse(model.expiration_date))
      ? new Date(Math.min(Date.parse(priceExpiry), Date.parse(model.expiration_date))).toISOString()
      : priceExpiry;
  const source = `openrouter:/api/v1/models#${model.id}`;
  const declared = (scope: string): EvidenceRecord => ({
    kind: 'declared',
    source,
    observedAt,
    expiresAt: expiry,
    scope,
  });
  const evidence: [EvidenceRecord, ...EvidenceRecord[]] = [
    declared('price'),
    declared('capacity'),
    declared('tools'),
  ];
  for (const [name, state] of Object.entries(modalities)) {
    if (state === 'verified') evidence.push(declared(`modality:${name}`));
  }

  const profile: CandidateProfile = {
    candidateId: candidateIdFor(model.id) as never,
    revision: `rev_${hashOf({
      id: model.id,
      slug: model.canonical_slug,
      pricing: model.pricing,
      context: model.context_length,
      top: model.top_provider,
      params,
      inputs: model.architecture?.input_modalities,
      observedAt,
    })}` as never,
    providerFamily: OPENROUTER_PROVIDER as never,
    model:
      model.canonical_slug === undefined
        ? { model: model.id, unresolvedAlias: true }
        : { model: model.id, resolvedRevision: model.canonical_slug, unresolvedAlias: false },
    modalities,
    tools: {
      genericToolCalling: capability(params, 'tools'),
      structuredOutput: capability(params, 'structured_outputs', 'response_format'),
    },
    capacity: capacity.value,
    endpoints: {
      regions: [OPENROUTER_REGION as never],
      providers: [OPENROUTER_PROVIDER as never],
      allowsLocal: false,
    },
    prices: {
      effectiveAt: observedAt,
      input: { currency: 'USD', perMillionUnits: input },
      output: { currency: 'USD', perMillionUnits: output },
      ...(cachedInput === undefined
        ? {}
        : { cachedInput: { currency: 'USD', perMillionUnits: cachedInput } }),
    },
    evidence,
    fixture: false,
  };
  if (!validatorFor('candidateProfile')(profile)) {
    return { ok: false, reason: 'mapped profile fails candidateProfile validation' };
  }
  return { ok: true, profile };
}

/** Compatibility wrapper: the mapped profile, or undefined when it cannot be mapped honestly. */
export function mapOpenRouterToProfile(
  model: OpenRouterModel,
  observedAt: string,
): CandidateProfile | undefined {
  const outcome = explainOpenRouterMapping(model, observedAt);
  return outcome.ok ? outcome.profile : undefined;
}

export async function fetchOpenRouterModels(
  fetchImpl: typeof fetch = fetch,
): Promise<OpenRouterModel[]> {
  const res = await fetchImpl('https://openrouter.ai/api/v1/models', {
    headers: { accept: 'application/json' },
  });
  if (!res.ok) throw new Error(`openrouter fetch failed: ${res.status}`);
  const data = (await res.json()) as { data?: OpenRouterModel[] };
  if (!Array.isArray(data.data)) throw new Error('openrouter response missing data array');
  return data.data;
}

export async function ingestCatalog(params: {
  readonly fetchImpl?: typeof fetch;
  readonly observedAt?: string;
  readonly dryRun?: boolean;
  readonly catalogStore: CatalogStore;
  readonly sourceVersion?: string;
  /** Exact OpenRouter IDs to import (the reviewed shortlist). Omit to map every listed model. */
  readonly include?: readonly string[];
  /** Optional cap on the number of mapped profiles, applied after `include`. */
  readonly maxCandidates?: number;
}): Promise<IngestResult> {
  const observedAt = params.observedAt ?? new Date().toISOString();
  const dryRun = params.dryRun ?? true;
  const models = await fetchOpenRouterModels(params.fetchImpl ?? fetch);
  const byId = new Map(models.map((model) => [model.id, model]));

  const wanted = params.include ?? models.map((model) => model.id);
  const missing = wanted.filter((id) => !byId.has(id));
  const profiles: CandidateProfile[] = [];
  const rejected: { id: string; reason: string }[] = [];
  for (const id of wanted) {
    const model = byId.get(id);
    if (!model) continue;
    if (params.maxCandidates !== undefined && profiles.length >= params.maxCandidates) break;
    const outcome = explainOpenRouterMapping(model, observedAt);
    if (outcome.ok) profiles.push(outcome.profile);
    else rejected.push({ id, reason: outcome.reason });
  }

  const sourceVersion = params.sourceVersion ?? `openrouter@${observedAt}`;
  const revision =
    `rev_${hashOf({ candidates: profiles.map((c) => c.revision), sourceVersion })}` as RevisionId;

  const active = await params.catalogStore.getActiveSnapshot().catch(() => null);
  const beforeIds = new Set((active?.records ?? []).map((r) => r.candidateId));
  const afterIds = new Set(profiles.map((c) => c.candidateId));
  const added = [...afterIds].filter((id) => !beforeIds.has(id));
  const removed = [...beforeIds].filter((id) => !afterIds.has(id));
  const diff = `+${added.join(',')} -${removed.join(',')} @${sourceVersion}`;

  if (!dryRun) {
    // Staging only. Activation is a separate, reviewed publishStagedCatalog call.
    for (const profile of profiles) {
      const staged = await params.catalogStore.stageRevision(profile);
      if (!staged.ok) {
        throw new Error(`stage failed for ${profile.candidateId}: ${staged.error.message}`);
      }
    }
  }

  return { profiles, rejected, missing, sourceVersion, revision, diff, dryRun };
}

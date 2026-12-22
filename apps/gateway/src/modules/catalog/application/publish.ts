// Catalog repository and atomic snapshot publication (T021). PostgreSQL
// adapter plus publication service behind the catalog module boundary.
// Staged revisions accumulate as source of truth; readers only ever see one
// complete published snapshot, flipped atomically under an advisory lock.
// Failed or conflicting publishes preserve the previous active snapshot:
// disputed revisions never activate until reviewed. Fixture records publish
// only with explicit development opt-in. Snapshot usability honors
// field-specific freshness; enforcement stays with eligibility (T010).
import { detectConflicts, validateCatalogUpload } from '../domain/profiles.js';
import { digestCanonical, makeError } from '@heimdall/contracts';
import type { CandidateId, CandidateProfile, HeimdallError, RevisionId } from '@heimdall/contracts';
import type pg from 'pg';
import { withTransaction } from '../../../platform/db.js';

function digestOf(profile: CandidateProfile): string {
  return digestCanonical(profile);
}

export interface SnapshotPayload {
  readonly revision: RevisionId;
  readonly records: CandidateProfile[];
  readonly createdAt: string;
  /** Reviewed resolutions that overrode conflict quarantine, with reasons. */
  readonly approvals?: { revision: RevisionId; approvedAt: string; reason: string }[];
}

export type CatalogResult<T> =
  | { readonly ok: true; readonly value: T }
  | { readonly ok: false; readonly error: HeimdallError };

function fail<T>(code: 'INVALID_REQUEST' | 'POLICY_DENIED', message: string): CatalogResult<T> {
  return { ok: false, error: makeError(code, message) };
}

export function createCatalogStore(pool: pg.Pool) {
  async function stageRevision(profile: CandidateProfile): Promise<CatalogResult<void>> {
    const upload = validateCatalogUpload([profile], { allowFixture: true });
    if (!upload.ok) return upload;
    // One transaction: a partial failure stages nothing. A colliding revision
    // id with a different payload is rejected instead of mixing old profile
    // rows with new evidence and prices.
    try {
      await withTransaction(pool, async (client) => {
        const existing = await client.query(
          `SELECT profile FROM catalog.profile_revisions WHERE id = $1`,
          [profile.revision],
        );
        const row = existing.rows[0] as { profile: CandidateProfile } | undefined;
        if (row && digestOf(row.profile) !== digestOf(profile)) {
          throw new Error(`revision collision for ${profile.revision}`);
        }
        await client.query(
          `INSERT INTO catalog.candidates (id, provider_family, model)
           VALUES ($1, $2, $3)
           ON CONFLICT (id) DO UPDATE SET provider_family = EXCLUDED.provider_family, model = EXCLUDED.model`,
          [profile.candidateId, profile.providerFamily, JSON.stringify(profile.model)],
        );
        const inserted = await client.query(
          `INSERT INTO catalog.profile_revisions (id, candidate_id, profile)
           VALUES ($1, $2, $3)
           ON CONFLICT (id) DO NOTHING
           RETURNING id`,
          [profile.revision, profile.candidateId, JSON.stringify(profile)],
        );
        if ((inserted.rowCount ?? 0) === 0) return;
        for (const record of profile.evidence) {
          await client.query(
            `INSERT INTO catalog.evidence (candidate_id, record, observed_at)
             VALUES ($1, $2, $3)`,
            [profile.candidateId, JSON.stringify(record), record.observedAt],
          );
        }
        await client.query(
          `INSERT INTO catalog.price_schedules (candidate_id, schedule, effective_at)
           VALUES ($1, $2, $3)`,
          [profile.candidateId, JSON.stringify(profile.prices), profile.prices.effectiveAt],
        );
      });
    } catch (error) {
      if ((error as Error).message.startsWith('revision collision')) {
        return fail('INVALID_REQUEST', (error as Error).message);
      }
      throw error;
    }
    return { ok: true, value: undefined };
  }

  async function stagedRecords(): Promise<CandidateProfile[]> {
    const rows = await pool.query(
      `SELECT profile FROM catalog.profile_revisions ORDER BY created_at, id`,
    );
    return (rows.rows as { profile: CandidateProfile }[]).map((row) => row.profile);
  }

  /** Latest staged revision per candidate: the only set publishable as one snapshot. */
  async function latestStagedRecords(): Promise<CandidateProfile[]> {
    const rows = await pool.query(
      `SELECT DISTINCT ON (candidate_id) candidate_id, profile FROM catalog.profile_revisions
       ORDER BY candidate_id, created_at DESC, id DESC`,
    );
    return (rows.rows as { candidate_id: string; profile: CandidateProfile }[]).map(
      (row) => row.profile,
    );
  }

  async function getActiveSnapshot(): Promise<SnapshotPayload | null> {
    const rows = await pool.query(
      `SELECT payload FROM catalog.snapshots WHERE active ORDER BY created_at DESC LIMIT 1`,
    );
    const row = rows.rows[0] as { payload: SnapshotPayload } | undefined;
    return row ? (row.payload as SnapshotPayload) : null;
  }

  async function activateSnapshot(revision: RevisionId, payload: SnapshotPayload): Promise<void> {
    await withTransaction(pool, async (client) => {
      await client.query('SELECT pg_advisory_xact_lock(hashtext($1))', [
        'heimdall_catalog_publish',
      ]);
      // Deactivate first: concurrent publishers serialize on the lock and the
      // partial unique index guarantees readers never see two active rows.
      await client.query(`UPDATE catalog.snapshots SET active = FALSE WHERE active`);
      await client.query(
        `INSERT INTO catalog.snapshots (id, payload, active) VALUES ($1, $2, TRUE)`,
        [revision, JSON.stringify(payload)],
      );
    });
  }

  async function rollbackSnapshot(revision: RevisionId): Promise<CatalogResult<SnapshotPayload>> {
    const rows = await pool.query(`SELECT payload FROM catalog.snapshots WHERE id = $1`, [
      revision,
    ]);
    const row = rows.rows[0] as { payload: SnapshotPayload } | undefined;
    if (!row) return fail('INVALID_REQUEST', `unknown snapshot revision ${revision}`);
    await withTransaction(pool, async (client) => {
      await client.query('SELECT pg_advisory_xact_lock(hashtext($1))', [
        'heimdall_catalog_publish',
      ]);
      await client.query(`UPDATE catalog.snapshots SET active = FALSE WHERE active`);
      await client.query(`UPDATE catalog.snapshots SET active = TRUE WHERE id = $1`, [revision]);
    });
    const active = await getActiveSnapshot();
    if (!active) return fail('INVALID_REQUEST', 'rollback left no active snapshot');
    return { ok: true, value: active };
  }

  async function acquireRefreshLease(
    scope: string,
    owner: string,
    ttlMs: number,
    nowMs: number,
  ): Promise<boolean> {
    if (scope.length === 0 || owner.length === 0 || !Number.isFinite(ttlMs) || ttlMs <= 0) {
      return false;
    }
    const expiresAt = new Date(nowMs + ttlMs).toISOString();
    const nowIso = new Date(nowMs).toISOString();
    const updated = await pool.query(
      `INSERT INTO catalog.refresh_leases (scope, owner, expires_at)
       VALUES ($1, $2, $3)
       ON CONFLICT (scope) DO UPDATE
         SET owner = EXCLUDED.owner, expires_at = EXCLUDED.expires_at, updated_at = now()
         WHERE catalog.refresh_leases.expires_at <= $4
            OR catalog.refresh_leases.owner = EXCLUDED.owner
       RETURNING scope`,
      [scope, owner, expiresAt, nowIso],
    );
    return (updated.rowCount ?? 0) === 1;
  }

  async function releaseRefreshLease(scope: string, owner: string): Promise<void> {
    await pool.query(
      // '-infinity', not now(): callers pass their own clock to acquire, so a release
      // must read as expired under any clock (the old form failed once the wall
      // clock passed the caller's injected time).
      `UPDATE catalog.refresh_leases SET expires_at = '-infinity'::timestamptz
       WHERE scope = $1 AND owner = $2`,
      [scope, owner],
    );
  }

  return {
    stageRevision,
    stagedRecords,
    latestStagedRecords,
    getActiveSnapshot,
    activateSnapshot,
    rollbackSnapshot,
    acquireRefreshLease,
    releaseRefreshLease,
  };
}

export type CatalogStore = ReturnType<typeof createCatalogStore>;

/** Candidates in a snapshot whose evidence is all expired at nowMs. */
export function snapshotBlockedCandidates(payload: SnapshotPayload, nowMs: number): CandidateId[] {
  return payload.records
    .filter((record) =>
      record.evidence.every(
        (entry) => entry.expiresAt !== undefined && Date.parse(entry.expiresAt) <= nowMs,
      ),
    )
    .map((record) => record.candidateId);
}

/** Snapshot usability: young enough and carrying at least one record. */
export function snapshotUsable(payload: SnapshotPayload, nowMs: number, maxAgeMs: number): boolean {
  if (payload.records.length === 0) return false;
  const createdAt = Date.parse(payload.createdAt);
  if (Number.isNaN(createdAt)) return false;
  return nowMs - createdAt <= maxAgeMs;
}

export interface PublishOptions {
  readonly snapshotId: RevisionId;
  /** Development opt-in for fixture records. Production always passes false. */
  readonly allowFixture: boolean;
  readonly createdAt: string;
  /**
   * Reviewed resolutions promoting conflicting revisions. Each approval
   * carries its reason into the snapshot payload for audit. Absent approvals
   * quarantine as before.
   */
  readonly approvals?: { revision: RevisionId; approvedAt: string; reason: string }[];
}

/**
 * Publish staged revisions as one atomic snapshot. Conflicts against the
 * active snapshot quarantine the publish (previous snapshot preserved) unless
 * the conflicting revision carries a reviewed approval; fixture records
 * require explicit opt-in.
 */
export async function publishStagedCatalog(
  store: CatalogStore,
  records: CandidateProfile[],
  options: PublishOptions,
): Promise<CatalogResult<SnapshotPayload>> {
  const upload = validateCatalogUpload(records, { allowFixture: options.allowFixture });
  if (!upload.ok) return upload;
  const approved = new Set((options.approvals ?? []).map((approval) => approval.revision));
  const active = await store.getActiveSnapshot();
  if (active) {
    const conflicts: string[] = [];
    for (const record of upload.records) {
      if (approved.has(record.revision)) continue;
      const previous = active.records.find((r) => r.candidateId === record.candidateId);
      if (previous) conflicts.push(...detectConflicts(previous, record));
    }
    if (conflicts.length > 0) {
      return fail('POLICY_DENIED', `quarantined by conflicts: ${conflicts.join('; ')}`);
    }
  }
  for (const approval of options.approvals ?? []) {
    if (approval.reason.length === 0) {
      return fail('INVALID_REQUEST', 'approvals require a recorded reason');
    }
  }
  const payload: SnapshotPayload = {
    revision: options.snapshotId,
    records: upload.records,
    createdAt: options.createdAt,
    ...(options.approvals === undefined || options.approvals.length === 0
      ? {}
      : {
          approvals: options.approvals.map((approval) => ({
            revision: approval.revision,
            approvedAt: approval.approvedAt,
            reason: approval.reason,
          })),
        }),
  };
  await store.activateSnapshot(options.snapshotId, payload);
  return { ok: true, value: payload };
}

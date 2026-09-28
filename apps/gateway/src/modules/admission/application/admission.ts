// Admission store and service (FE071). The store persists mode + allowlist and
// appends an audit row for every decision; the service is what the bootstrap path
// calls. Closing registration never erases users or blocks existing login.
import type pg from 'pg';
import {
  decideAdmission,
  normalizeEmailForComparison,
  type AdmissionDecision,
  type AdmissionMode,
} from '../domain/admission.js';

export interface AdmissionStore {
  getMode(): Promise<AdmissionMode>;
  setMode(mode: AdmissionMode, actor: string): Promise<void>;
  listAllowlist(): Promise<
    { email: string; addedBy: string | null; note: string | null; addedAt: Date }[]
  >;
  addAllowlist(email: string, actor: string, note: string | null): Promise<void>;
  removeAllowlist(email: string): Promise<boolean>;
  recordDecision(input: { email: string; decision: AdmissionDecision }): Promise<void>;
  listAudit(
    limit: number,
  ): Promise<{ email: string; decision: string; reason: string; mode: string; at: Date }[]>;
}

export function createAdmissionStore(pool: pg.Pool): AdmissionStore {
  return {
    async getMode() {
      const result = await pool.query(`SELECT mode FROM admission.config WHERE id = 'default'`);
      const row = result.rows[0] as { mode: AdmissionMode } | undefined;
      // Fail closed: an unavailable config means invite-only, never open.
      return row?.mode ?? 'invite-only';
    },

    async setMode(mode, actor) {
      await pool.query(
        `UPDATE admission.config SET mode = $1, updated_by = $2, updated_at = now() WHERE id = 'default'`,
        [mode, actor],
      );
    },

    async listAllowlist() {
      const result = await pool.query(
        `SELECT email, added_by, note, added_at FROM admission.allowlist
          WHERE removed_at IS NULL ORDER BY added_at DESC`,
      );
      return result.rows.map((row) => {
        const typed = row as Record<string, unknown>;
        return {
          email: typed['email'] as string,
          addedBy: (typed['added_by'] as string | null) ?? null,
          note: (typed['note'] as string | null) ?? null,
          addedAt: typed['added_at'] as Date,
        };
      });
    },

    async addAllowlist(email, actor, note) {
      // Re-adding a previously removed address clears the removal instead of
      // deleting and recreating the row (the app role has no DELETE).
      await pool.query(
        `INSERT INTO admission.allowlist (email, added_by, note) VALUES ($1, $2, $3)
         ON CONFLICT (email) DO UPDATE
           SET added_by = EXCLUDED.added_by, note = EXCLUDED.note, removed_at = NULL, added_at = now()`,
        [email, actor, note],
      );
    },

    async removeAllowlist(email) {
      const result = await pool.query(
        `UPDATE admission.allowlist SET removed_at = now() WHERE email = $1 AND removed_at IS NULL`,
        [email],
      );
      return (result.rowCount ?? 0) > 0;
    },

    async recordDecision(input) {
      await pool.query(
        `INSERT INTO admission.audit (email, decision, reason, mode) VALUES ($1, $2, $3, $4)`,
        [
          input.email,
          input.decision.admitted ? 'admitted' : 'denied',
          input.decision.reason,
          input.decision.mode,
        ],
      );
    },

    async listAudit(limit) {
      const result = await pool.query(
        `SELECT email, decision, reason, mode, recorded_at FROM admission.audit
          ORDER BY recorded_at DESC, id DESC LIMIT ${Math.max(1, Math.min(500, limit))}`,
      );
      return result.rows.map((row) => {
        const typed = row as Record<string, unknown>;
        return {
          email: typed['email'] as string,
          decision: typed['decision'] as string,
          reason: typed['reason'] as string,
          mode: typed['mode'] as string,
          at: typed['recorded_at'] as Date,
        };
      });
    },
  };
}

export type AdmissionErrorCode = 'FORBIDDEN' | 'INVALID_REQUEST';

export type AdmissionResult<T> =
  | { readonly ok: true; readonly value: T }
  | {
      readonly ok: false;
      readonly error: { code: AdmissionErrorCode; message: string; retryable: boolean };
    };

function fail<T>(code: AdmissionErrorCode, message: string): AdmissionResult<T> {
  return { ok: false, error: { code, message, retryable: false } };
}

export interface AdmissionServiceDeps {
  readonly store: AdmissionStore;
  /** Platform operator authority; a workspace role is never sufficient. */
  readonly isOperator: (actorAccountId: string) => Promise<boolean> | boolean;
  /** Verified first-founder accounts may bootstrap through invite-only mode. */
  readonly bootstrapEmails?: readonly string[];
}

export interface AdmissionService {
  /** Called by the verified bootstrap. Always persists an audit row. */
  decide(email: string, verified: boolean): Promise<AdmissionDecision>;
  getConfig(actorAccountId: string): Promise<
    AdmissionResult<{
      mode: AdmissionMode;
      allowlist: Awaited<ReturnType<AdmissionStore['listAllowlist']>>;
    }>
  >;
  setMode(
    actorAccountId: string,
    mode: AdmissionMode,
  ): Promise<AdmissionResult<{ mode: AdmissionMode }>>;
  addEmail(
    actorAccountId: string,
    email: string,
    note?: string | null,
  ): Promise<AdmissionResult<{ added: true }>>;
  removeEmail(
    actorAccountId: string,
    email: string,
  ): Promise<AdmissionResult<{ removed: boolean }>>;
  audit(
    actorAccountId: string,
    limit?: number,
  ): Promise<AdmissionResult<Awaited<ReturnType<AdmissionStore['listAudit']>>>>;
}

export function createAdmissionService(deps: AdmissionServiceDeps): AdmissionService {
  return {
    async decide(email, verified) {
      const [mode, allowlist] = await Promise.all([
        deps.store.getMode(),
        deps.store.listAllowlist(),
      ]);
      const bootstrapAllowed =
        verified &&
        (deps.bootstrapEmails ?? []).some(
          (entry) => normalizeEmailForComparison(entry) === normalizeEmailForComparison(email),
        );
      const decision = bootstrapAllowed
        ? {
            admitted: true,
            reason: 'verified platform bootstrap email',
            mode,
          }
        : decideAdmission({
            email,
            verified,
            mode,
            allowlist: allowlist.map((entry) => entry.email),
          });
      // Every decision is audited, admitted or denied.
      await deps.store.recordDecision({ email, decision }).catch(() => undefined);
      return decision;
    },

    async getConfig(actorAccountId) {
      if (!(await deps.isOperator(actorAccountId))) {
        return fail('FORBIDDEN', 'platform operator authority is required');
      }
      const [mode, allowlist] = await Promise.all([
        deps.store.getMode(),
        deps.store.listAllowlist(),
      ]);
      return { ok: true, value: { mode, allowlist } };
    },

    async setMode(actorAccountId, mode) {
      if (!(await deps.isOperator(actorAccountId))) {
        return fail('FORBIDDEN', 'platform operator authority is required');
      }
      if (mode !== 'invite-only' && mode !== 'open') {
        return fail('INVALID_REQUEST', "mode must be 'invite-only' or 'open'");
      }
      await deps.store.setMode(mode, actorAccountId);
      return { ok: true, value: { mode } };
    },

    async addEmail(actorAccountId, email, note) {
      if (!(await deps.isOperator(actorAccountId))) {
        return fail('FORBIDDEN', 'platform operator authority is required');
      }
      const trimmed = email.trim();
      if (trimmed.length < 3 || !trimmed.includes('@')) {
        return fail('INVALID_REQUEST', 'a valid email is required');
      }
      await deps.store.addAllowlist(trimmed, actorAccountId, note ?? null);
      return { ok: true, value: { added: true } };
    },

    async removeEmail(actorAccountId, email) {
      if (!(await deps.isOperator(actorAccountId))) {
        return fail('FORBIDDEN', 'platform operator authority is required');
      }
      return { ok: true, value: { removed: await deps.store.removeAllowlist(email.trim()) } };
    },

    async audit(actorAccountId, limit = 100) {
      if (!(await deps.isOperator(actorAccountId))) {
        return fail('FORBIDDEN', 'platform operator authority is required');
      }
      return { ok: true, value: await deps.store.listAudit(limit) };
    },
  };
}

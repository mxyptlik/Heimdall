// Identity PostgreSQL adapter (FE015). Digest-only session storage; atomic
// single-use login state; conservative email matching (verbatim, case-folded
// for uniqueness only — no dot/plus stripping).
import { randomUUID } from 'node:crypto';
import type { Pool, PoolClient } from 'pg';
import { hashToken, type VerifiedIdentity } from '../domain/identity.js';

export interface LoginStateRecord {
  readonly state: string;
  readonly provider: string;
  readonly nonce: string;
  readonly codeVerifier: string;
  readonly returnTo: string;
  readonly expiresAt: Date;
}

export interface AccountRecord {
  readonly accountId: string;
  readonly primaryEmail: string;
  readonly emailVerified: boolean;
  readonly fullName: string;
  readonly displayName: string | null;
  readonly company: string | null;
  readonly role: string | null;
  readonly intendedUse: string | null;
  readonly bio: string | null;
  readonly status: 'active' | 'suspended' | 'closed';
  readonly createdAt: Date;
  readonly updatedAt: Date;
}

export interface SessionRecord {
  readonly sessionId: string;
  readonly accountId: string;
  readonly csrfToken: string;
  readonly expiresAt: Date;
  readonly revokedAt: Date | null;
}

export interface ProfilePatch {
  readonly fullName?: string | undefined;
  readonly company?: string | null;
  readonly role?: string | null;
  readonly intendedUse?: string | null;
  readonly bio?: string | null;
}

export interface IdentityStore {
  findLinkedAccount(identity: VerifiedIdentity): Promise<AccountRecord | null>;
  createLoginState(record: LoginStateRecord): Promise<void>;
  /** Atomically consume a state; a second claim returns null (replay rejected). */
  claimLoginState(state: string, nowMs: number): Promise<LoginStateRecord | null>;
  upsertAccountFromIdentity(
    identity: VerifiedIdentity,
    nowMs: number,
  ): Promise<{ accountId: string; created: boolean }>;
  createSession(input: {
    accountId: string;
    token: string;
    csrfToken: string;
    nowMs: number;
    expiresAtMs: number;
    userAgent?: string;
    ipHash?: string;
  }): Promise<SessionRecord>;
  findActiveSession(token: string, nowMs: number): Promise<SessionRecord | null>;
  revokeSession(token: string, nowMs: number): Promise<boolean>;
  /** The account's own live sessions, most recently seen first (FE050). */
  listSessions(
    accountId: string,
    nowMs: number,
  ): Promise<
    {
      sessionId: string;
      createdAt: string;
      expiresAt: string;
      lastSeenAt: string;
      userAgent: string | null;
    }[]
  >;
  /** Revoke one of the account's sessions; a mismatched account is a no-op. */
  revokeSessionById(accountId: string, sessionId: string, nowMs: number): Promise<boolean>;
  getAccount(accountId: string): Promise<AccountRecord | null>;
  updateAccount(
    accountId: string,
    patch: ProfilePatch,
    nowMs: number,
  ): Promise<AccountRecord | null>;
}

export class IdentityLinkConflictError extends Error {
  constructor() {
    super('an account already exists for this email; sign in with its linked identity first');
    this.name = 'IdentityLinkConflictError';
  }
}

function accountId(): string {
  return `acc_${randomUUID().replace(/-/g, '').slice(0, 16)}`;
}

function mapAccount(row: Record<string, unknown>): AccountRecord {
  return {
    accountId: row['id'] as string,
    primaryEmail: row['primary_email'] as string,
    emailVerified: row['email_verified_at'] !== null && row['email_verified_at'] !== undefined,
    fullName: row['full_name'] as string,
    displayName: (row['display_name'] as string | null) ?? null,
    company: (row['company'] as string | null) ?? null,
    role: (row['role'] as string | null) ?? null,
    intendedUse: (row['intended_use'] as string | null) ?? null,
    bio: (row['bio'] as string | null) ?? null,
    status: row['status'] as AccountRecord['status'],
    createdAt: row['created_at'] as Date,
    updatedAt: row['updated_at'] as Date,
  };
}

export function createIdentityStore(pool: Pool): IdentityStore {
  async function upsertAccountFromIdentity(
    identity: VerifiedIdentity,
    nowMs: number,
  ): Promise<{ accountId: string; created: boolean }> {
    const client: PoolClient = await pool.connect();
    try {
      await client.query('BEGIN');
      const existingLink = await client.query(
        `SELECT account_id FROM identity.external_identities WHERE provider = $1 AND subject = $2`,
        [identity.provider, identity.subject],
      );
      let id: string;
      let created = false;
      if (existingLink.rows[0]) {
        id = (existingLink.rows[0] as { account_id: string }).account_id;
        // Backfill a verified-email projection when an existing OIDC identity
        // has since completed provider verification for the same address.
        await client.query(
          `UPDATE identity.accounts
              SET email_verified_at = COALESCE(email_verified_at, to_timestamp($3 / 1000.0))
            WHERE id = $1 AND lower(primary_email) = lower($2)`,
          [id, identity.email, nowMs],
        );
      } else {
        const existingAccount = await client.query(
          `SELECT id FROM identity.accounts WHERE lower(primary_email) = lower($1)`,
          [identity.email],
        );
        if (existingAccount.rows[0]) {
          // Matching email is not proof that two identity-provider subjects
          // belong to the same person. Account linking needs an authenticated,
          // explicit linking flow; until that exists, fail closed.
          throw new IdentityLinkConflictError();
        } else {
          id = accountId();
          created = true;
          await client.query(
            `INSERT INTO identity.accounts
               (id, primary_email, email_verified_at, full_name, display_name, created_at, updated_at)
             VALUES ($1, $2, $3, $4, $5, to_timestamp($6 / 1000.0), to_timestamp($6 / 1000.0))`,
            [
              id,
              identity.email,
              identity.emailVerified ? new Date(nowMs) : null,
              identity.fullName,
              identity.displayName ?? null,
              nowMs,
            ],
          );
        }
        await client.query(
          `INSERT INTO identity.external_identities (id, account_id, provider, subject, email, created_at)
           VALUES ($1, $2, $3, $4, $5, to_timestamp($6 / 1000.0))
           ON CONFLICT (provider, subject) DO NOTHING`,
          [
            `ext_${randomUUID().replace(/-/g, '').slice(0, 16)}`,
            id,
            identity.provider,
            identity.subject,
            identity.email,
            nowMs,
          ],
        );
      }
      await client.query('COMMIT');
      return { accountId: id, created };
    } catch (error) {
      await client.query('ROLLBACK').catch(() => undefined);
      if ((error as { code?: string }).code === '23505') throw new IdentityLinkConflictError();
      throw error;
    } finally {
      client.release();
    }
  }

  return {
    async findLinkedAccount(identity) {
      const result = await pool.query(
        `SELECT a.* FROM identity.external_identities e
          JOIN identity.accounts a ON a.id = e.account_id
         WHERE e.provider = $1 AND e.subject = $2`,
        [identity.provider, identity.subject],
      );
      const row = result.rows[0] as Record<string, unknown> | undefined;
      return row ? mapAccount(row) : null;
    },

    upsertAccountFromIdentity,

    async createLoginState(record) {
      await pool.query(
        `INSERT INTO identity.login_states (state, provider, nonce, code_verifier, return_to, created_at, expires_at)
         VALUES ($1, $2, $3, $4, $5, now(), to_timestamp($6 / 1000.0))`,
        [
          record.state,
          record.provider,
          record.nonce,
          record.codeVerifier,
          record.returnTo,
          record.expiresAt.getTime(),
        ],
      );
    },

    async claimLoginState(state, nowMs) {
      const result = await pool.query(
        `UPDATE identity.login_states
            SET consumed_at = to_timestamp($2 / 1000.0)
          WHERE state = $1 AND consumed_at IS NULL AND expires_at > to_timestamp($2 / 1000.0)
          RETURNING state, provider, nonce, code_verifier, return_to, expires_at`,
        [state, nowMs],
      );
      const row = result.rows[0] as Record<string, unknown> | undefined;
      if (!row) return null;
      return {
        state: row['state'] as string,
        provider: row['provider'] as string,
        nonce: row['nonce'] as string,
        codeVerifier: row['code_verifier'] as string,
        returnTo: row['return_to'] as string,
        expiresAt: row['expires_at'] as Date,
      };
    },

    async createSession(input) {
      const sessionId = `ses_${randomUUID().replace(/-/g, '').slice(0, 20)}`;
      await pool.query(
        `INSERT INTO identity.sessions
           (id, account_id, token_hash, csrf_token, created_at, expires_at, last_seen_at, user_agent, ip_hash)
         VALUES ($1, $2, $3, $4, to_timestamp($5 / 1000.0), to_timestamp($6 / 1000.0), to_timestamp($5 / 1000.0), $7, $8)`,
        [
          sessionId,
          input.accountId,
          hashToken(input.token),
          input.csrfToken,
          input.nowMs,
          input.expiresAtMs,
          input.userAgent ?? null,
          input.ipHash ?? null,
        ],
      );
      return {
        sessionId,
        accountId: input.accountId,
        csrfToken: input.csrfToken,
        expiresAt: new Date(input.expiresAtMs),
        revokedAt: null,
      };
    },

    async findActiveSession(token, nowMs) {
      const result = await pool.query(
        `SELECT id, account_id, csrf_token, expires_at, revoked_at
           FROM identity.sessions
          WHERE token_hash = $1`,
        [hashToken(token)],
      );
      const row = result.rows[0] as Record<string, unknown> | undefined;
      if (!row) return null;
      const revokedAt = (row['revoked_at'] as Date | null) ?? null;
      const expiresAt = row['expires_at'] as Date;
      if (revokedAt !== null || expiresAt.getTime() <= nowMs) return null;
      await pool.query(`UPDATE identity.sessions SET last_seen_at = now() WHERE id = $1`, [
        row['id'],
      ]);
      return {
        sessionId: row['id'] as string,
        accountId: row['account_id'] as string,
        csrfToken: row['csrf_token'] as string,
        expiresAt,
        revokedAt,
      };
    },

    async revokeSession(token, nowMs) {
      const result = await pool.query(
        `UPDATE identity.sessions SET revoked_at = to_timestamp($2 / 1000.0)
          WHERE token_hash = $1 AND revoked_at IS NULL`,
        [hashToken(token), nowMs],
      );
      return (result.rowCount ?? 0) > 0;
    },

    async listSessions(accountId, nowMs) {
      const result = await pool.query(
        `SELECT id, created_at, expires_at, last_seen_at, user_agent
           FROM identity.sessions
          WHERE account_id = $1 AND revoked_at IS NULL AND expires_at > to_timestamp($2 / 1000.0)
          ORDER BY last_seen_at DESC`,
        [accountId, nowMs],
      );
      return result.rows.map((row) => {
        const r = row as Record<string, unknown>;
        return {
          sessionId: r['id'] as string,
          createdAt: new Date(r['created_at'] as string).toISOString(),
          expiresAt: new Date(r['expires_at'] as string).toISOString(),
          lastSeenAt: new Date(r['last_seen_at'] as string).toISOString(),
          userAgent: (r['user_agent'] as string | null) ?? null,
        };
      });
    },

    /**
     * Revoke one of the account's own sessions. The account id is part of the
     * predicate, so an id alone can never revoke another account's session.
     */
    async revokeSessionById(accountId, sessionId, nowMs) {
      const result = await pool.query(
        `UPDATE identity.sessions SET revoked_at = to_timestamp($3 / 1000.0)
          WHERE id = $1 AND account_id = $2 AND revoked_at IS NULL`,
        [sessionId, accountId, nowMs],
      );
      return (result.rowCount ?? 0) > 0;
    },

    async getAccount(id) {
      const result = await pool.query(`SELECT * FROM identity.accounts WHERE id = $1`, [id]);
      const row = result.rows[0] as Record<string, unknown> | undefined;
      return row ? mapAccount(row) : null;
    },

    async updateAccount(id, patch, nowMs) {
      const result = await pool.query(
        `UPDATE identity.accounts
            SET full_name = COALESCE($2, full_name),
                company = CASE WHEN $3::boolean THEN $4 ELSE company END,
                role = CASE WHEN $5::boolean THEN $6 ELSE role END,
                intended_use = CASE WHEN $7::boolean THEN $8 ELSE intended_use END,
                bio = CASE WHEN $9::boolean THEN $10 ELSE bio END,
                updated_at = to_timestamp($11 / 1000.0)
          WHERE id = $1
          RETURNING *`,
        [
          id,
          patch.fullName ?? null,
          'company' in patch,
          patch.company ?? null,
          'role' in patch,
          patch.role ?? null,
          'intendedUse' in patch,
          patch.intendedUse ?? null,
          'bio' in patch,
          patch.bio ?? null,
          nowMs,
        ],
      );
      const row = result.rows[0] as Record<string, unknown> | undefined;
      return row ? mapAccount(row) : null;
    },
  };
}

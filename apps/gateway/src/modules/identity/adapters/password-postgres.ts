import { randomUUID } from 'node:crypto';
import type { Pool, PoolClient } from 'pg';
import type { AccountRecord } from './postgres.js';
import type { ChallengePurpose, PasswordAuthStore } from '../application/password-auth.js';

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

export function createPasswordAuthStore(pool: Pool): PasswordAuthStore {
  return {
    async createRegistration(input) {
      const client = await pool.connect();
      const id = `acc_${randomUUID().replace(/-/g, '').slice(0, 16)}`;
      try {
        await client.query('BEGIN');
        const result = await client.query(
          `INSERT INTO identity.accounts (id, primary_email, full_name, company, role, intended_use, bio, created_at, updated_at)
           VALUES ($1,$2,$3,$4,$5,$6,$7,to_timestamp($8 / 1000.0),to_timestamp($8 / 1000.0)) RETURNING *`,
          [
            id,
            input.email,
            input.fullName,
            input.company ?? null,
            input.role ?? null,
            input.intendedUse ?? null,
            input.bio ?? null,
            input.nowMs,
          ],
        );
        await client.query(
          `INSERT INTO identity.password_credentials (account_id, password_hash) VALUES ($1,$2)`,
          [id, input.passwordHash],
        );
        await client.query('COMMIT');
        return { accountId: id, account: mapAccount(result.rows[0] as Record<string, unknown>) };
      } catch (error) {
        await client.query('ROLLBACK').catch(() => undefined);
        throw error;
      } finally {
        client.release();
      }
    },
    async findPasswordAccount(email) {
      const result = await pool.query(
        `SELECT a.*, p.password_hash FROM identity.accounts a JOIN identity.password_credentials p ON p.account_id=a.id WHERE lower(a.primary_email)=lower($1)`,
        [email],
      );
      const row = result.rows[0] as Record<string, unknown> | undefined;
      return row
        ? {
            accountId: row['id'] as string,
            passwordHash: row['password_hash'] as string,
            account: mapAccount(row),
          }
        : null;
    },
    async setPassword(accountId, passwordHash, nowMs) {
      await pool.query(
        `UPDATE identity.password_credentials SET password_hash=$2, updated_at=to_timestamp($3 / 1000.0) WHERE account_id=$1`,
        [accountId, passwordHash, nowMs],
      );
    },
    async createChallenge(input) {
      const client = await pool.connect();
      try {
        await client.query('BEGIN');
        await client.query(`SELECT pg_advisory_xact_lock(hashtext($1))`, [
          `${input.accountId}:${input.purpose}`,
        ]);
        const recent = await client.query(
          `SELECT created_at FROM identity.email_challenges WHERE account_id=$1 AND purpose=$2 ORDER BY created_at DESC LIMIT 1`,
          [input.accountId, input.purpose],
        );
        if (
          recent.rows[0] &&
          new Date((recent.rows[0] as { created_at: Date }).created_at).getTime() >
            input.nowMs - 60_000
        ) {
          await client.query('COMMIT');
          return false;
        }
        await client.query(
          `UPDATE identity.email_challenges SET consumed_at=to_timestamp($3 / 1000.0) WHERE account_id=$1 AND purpose=$2 AND consumed_at IS NULL`,
          [input.accountId, input.purpose, input.nowMs],
        );
        await client.query(
          `INSERT INTO identity.email_challenges (id,account_id,purpose,code_digest,expires_at,created_at) VALUES ($1,$2,$3,$4,to_timestamp($5 / 1000.0),to_timestamp($6 / 1000.0))`,
          [
            randomUUID(),
            input.accountId,
            input.purpose,
            input.digest,
            input.expiresAtMs,
            input.nowMs,
          ],
        );
        await client.query('COMMIT');
        return true;
      } catch (error) {
        await client.query('ROLLBACK').catch(() => undefined);
        throw error;
      } finally {
        client.release();
      }
    },
    async verifyChallenge(input) {
      return this.consumeChallenge(input);
    },
    async consumeChallenge(input) {
      const client = await pool.connect();
      try {
        await client.query('BEGIN');
        const result = await client.query(
          `SELECT id, code_digest, attempts FROM identity.email_challenges
            WHERE account_id=$1 AND purpose=$2 AND consumed_at IS NULL AND expires_at > to_timestamp($3 / 1000.0)
            ORDER BY created_at DESC LIMIT 1 FOR UPDATE`,
          [input.accountId, input.purpose, input.nowMs],
        );
        const row = result.rows[0] as
          | { id: string; code_digest: string; attempts: number }
          | undefined;
        const valid = !!row && row.attempts < 5 && row.code_digest === input.digest;
        if (row)
          await client.query(
            `UPDATE identity.email_challenges SET attempts=attempts+1, consumed_at=CASE WHEN $3::boolean OR attempts+1 >= 5 THEN to_timestamp($2 / 1000.0) ELSE consumed_at END WHERE id=$1`,
            [row.id, input.nowMs, valid],
          );
        await client.query('COMMIT');
        return valid;
      } catch (error) {
        await client.query('ROLLBACK').catch(() => undefined);
        throw error;
      } finally {
        client.release();
      }
    },
    async verifyEmail(accountId, nowMs) {
      const result = await pool.query(
        `UPDATE identity.accounts SET email_verified_at=COALESCE(email_verified_at,to_timestamp($2 / 1000.0)), updated_at=to_timestamp($2 / 1000.0) WHERE id=$1 RETURNING *`,
        [accountId, nowMs],
      );
      const row = result.rows[0] as Record<string, unknown> | undefined;
      return row ? mapAccount(row) : null;
    },
    async consumeRecoveryAndSetPassword(input) {
      const client: PoolClient = await pool.connect();
      try {
        await client.query('BEGIN');
        const result = await client.query(
          `SELECT id, code_digest, attempts FROM identity.email_challenges WHERE account_id=$1 AND purpose=$2 AND consumed_at IS NULL AND expires_at > to_timestamp($3 / 1000.0) ORDER BY created_at DESC LIMIT 1 FOR UPDATE`,
          [input.accountId, input.purpose, input.nowMs],
        );
        const row = result.rows[0] as
          | { id: string; code_digest: string; attempts: number }
          | undefined;
        if (!row || row.attempts >= 5 || row.code_digest !== input.digest) {
          if (row)
            await client.query(
              `UPDATE identity.email_challenges SET attempts=attempts+1, consumed_at=CASE WHEN attempts+1 >= 5 THEN to_timestamp($2 / 1000.0) ELSE consumed_at END WHERE id=$1`,
              [row.id, input.nowMs],
            );
          await client.query('COMMIT');
          return false;
        }
        await client.query(
          `UPDATE identity.email_challenges SET consumed_at=to_timestamp($2 / 1000.0) WHERE id=$1`,
          [row.id, input.nowMs],
        );
        await client.query(
          `UPDATE identity.password_credentials SET password_hash=$2, updated_at=to_timestamp($3 / 1000.0) WHERE account_id=$1`,
          [input.accountId, input.passwordHash, input.nowMs],
        );
        await client.query('COMMIT');
        return true;
      } catch (error) {
        await client.query('ROLLBACK').catch(() => undefined);
        throw error;
      } finally {
        client.release();
      }
    },
    async revokeSessions(accountId, nowMs) {
      await pool.query(
        `UPDATE identity.sessions SET revoked_at=to_timestamp($2 / 1000.0) WHERE account_id=$1 AND revoked_at IS NULL`,
        [accountId, nowMs],
      );
    },
  };
}

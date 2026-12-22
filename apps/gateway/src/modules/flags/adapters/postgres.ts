// Feature registry store (FE069). Declarations and scoped rules are durable;
// every rule change appends to history so the console can show versions and roll
// back. Reads here never mutate.
import { randomUUID } from 'node:crypto';
import type pg from 'pg';
import type { FlagDeclaration, FlagRule } from '../domain/flags.js';

export interface FlagStore {
  listDeclarations(): Promise<FlagDeclaration[]>;
  upsertDeclaration(declaration: FlagDeclaration): Promise<void>;
  listRules(flagId?: string): Promise<FlagRule[]>;
  putRule(input: {
    flagId: string;
    scope: FlagRule['scope'];
    scopeId: string | null;
    enabled: boolean;
    reason: string;
    actor: string;
  }): Promise<FlagRule>;
  history(flagId: string): Promise<FlagRule[]>;
  revisionToken(): Promise<string>;
}

function mapDeclaration(row: Record<string, unknown>): FlagDeclaration {
  return {
    flagId: row['id'] as string,
    owner: row['owner'] as string,
    description: row['description'] as string,
    defaultEnabled: row['default_enabled'] as boolean,
    protected: row['protected'] as boolean,
    dependencies: (row['dependencies'] as string[]) ?? [],
    enforcementPoints: (row['enforcement_points'] as string[]) ?? [],
  };
}

function mapRule(row: Record<string, unknown>): FlagRule {
  return {
    flagId: row['flag_id'] as string,
    scope: row['scope'] as FlagRule['scope'],
    scopeId: (row['scope_id'] as string | null) ?? null,
    enabled: row['enabled'] as boolean,
    reason: row['reason'] as string,
    revision: row['revision'] as number,
  };
}

export function createFlagStore(pool: pg.Pool): FlagStore {
  return {
    async listDeclarations() {
      const result = await pool.query(`SELECT * FROM flags.registry ORDER BY id ASC`);
      return result.rows.map((row) => mapDeclaration(row as Record<string, unknown>));
    },

    async upsertDeclaration(declaration) {
      await pool.query(
        `INSERT INTO flags.registry
           (id, owner, description, default_enabled, protected, dependencies, enforcement_points)
         VALUES ($1, $2, $3, $4, $5, $6, $7)
         ON CONFLICT (id) DO UPDATE
           SET owner = EXCLUDED.owner,
               description = EXCLUDED.description,
               default_enabled = EXCLUDED.default_enabled,
               protected = EXCLUDED.protected,
               dependencies = EXCLUDED.dependencies,
               enforcement_points = EXCLUDED.enforcement_points,
               updated_at = now()`,
        [
          declaration.flagId,
          declaration.owner,
          declaration.description,
          declaration.defaultEnabled,
          declaration.protected,
          JSON.stringify(declaration.dependencies),
          JSON.stringify(declaration.enforcementPoints),
        ],
      );
    },

    async listRules(flagId) {
      const result = await pool.query(
        `SELECT * FROM flags.rules WHERE ($1::text IS NULL OR flag_id = $1) ORDER BY flag_id, scope, scope_id`,
        [flagId ?? null],
      );
      return result.rows.map((row) => mapRule(row as Record<string, unknown>));
    },

    async putRule(input) {
      const client = await pool.connect();
      try {
        await client.query('BEGIN');
        const existing = await client.query(
          `SELECT id, revision FROM flags.rules
            WHERE flag_id = $1 AND scope = $2 AND ($3::text IS NULL AND scope_id IS NULL OR scope_id = $3)`,
          [input.flagId, input.scope, input.scopeId],
        );
        const prior = existing.rows[0] as { id: string; revision: number } | undefined;
        const revision = (prior?.revision ?? 0) + 1;
        let ruleId: string;
        if (prior) {
          ruleId = prior.id;
          await client.query(
            `UPDATE flags.rules SET enabled = $2, reason = $3, revision = $4, created_by = $5, created_at = now()
              WHERE id = $1`,
            [ruleId, input.enabled, input.reason, revision, input.actor],
          );
        } else {
          ruleId = `rule_${randomUUID().replace(/-/g, '').slice(0, 16)}`;
          await client.query(
            `INSERT INTO flags.rules (id, flag_id, scope, scope_id, enabled, reason, revision, created_by)
             VALUES ($1, $2, $3, $4, $5, $6, $7, $8)`,
            [
              ruleId,
              input.flagId,
              input.scope,
              input.scopeId,
              input.enabled,
              input.reason,
              revision,
              input.actor,
            ],
          );
        }
        await client.query(
          `INSERT INTO flags.rule_history (rule_id, flag_id, scope, scope_id, enabled, reason, revision, actor)
           VALUES ($1, $2, $3, $4, $5, $6, $7, $8)`,
          [
            ruleId,
            input.flagId,
            input.scope,
            input.scopeId,
            input.enabled,
            input.reason,
            revision,
            input.actor,
          ],
        );
        await client.query('COMMIT');
        return {
          flagId: input.flagId,
          scope: input.scope,
          scopeId: input.scopeId,
          enabled: input.enabled,
          reason: input.reason,
          revision,
        };
      } catch (error) {
        await client.query('ROLLBACK').catch(() => undefined);
        throw error;
      } finally {
        client.release();
      }
    },

    async history(flagId) {
      const result = await pool.query(
        `SELECT flag_id, scope, scope_id, enabled, reason, revision
           FROM flags.rule_history WHERE flag_id = $1 ORDER BY recorded_at DESC, id DESC LIMIT 200`,
        [flagId],
      );
      return result.rows.map((row) => mapRule(row as Record<string, unknown>));
    },

    async revisionToken() {
      const result = await pool.query(
        `SELECT COALESCE(max(revision), 0) AS top, count(*)::int AS total FROM flags.rules`,
      );
      const row = result.rows[0] as { top: number; total: number };
      return `flags.v1.${row.total}.${row.top}`;
    },
  };
}

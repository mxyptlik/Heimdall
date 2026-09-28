// Versioned tool-library management (FE022). A saved library is definitions and
// metadata only: Heimdall selects tools, it never executes them, and storing a
// definition grants no runtime tool authorization.
import { randomUUID } from 'node:crypto';
import type pg from 'pg';
import type { ToolDefinition } from '@heimdall/contracts';
import { can } from '../../identity/public.js';

export type ToolErrorCode = 'FORBIDDEN' | 'INVALID_REQUEST' | 'CONFLICT' | 'NOT_FOUND';

export type ToolResult<T> =
  | { readonly ok: true; readonly value: T }
  | {
      readonly ok: false;
      readonly error: { code: ToolErrorCode; message: string; retryable: boolean };
    };

function fail<T>(code: ToolErrorCode, message: string): ToolResult<T> {
  return { ok: false, error: { code, message, retryable: code === 'CONFLICT' } };
}

export interface StoredTool {
  readonly toolId: string;
  readonly workspaceId: string;
  readonly applicationId: string | null;
  readonly version: string;
  readonly description: string;
  readonly inputSchema: Record<string, unknown>;
  readonly sideEffect: 'read' | 'write' | 'external';
  readonly essential: boolean;
  readonly bundle: string | null;
  readonly createdAt: Date;
}

export interface ToolWrite {
  readonly toolId: string;
  readonly version: string;
  readonly description: string;
  readonly inputSchema: Record<string, unknown>;
  readonly sideEffect: 'read' | 'write' | 'external';
  readonly essential?: boolean;
  readonly bundle?: string | null;
  readonly applicationId?: string | null;
}

/** Bounded schema depth/size so a hostile definition cannot be stored. */
export const MAX_SCHEMA_DEPTH = 12;
export const MAX_SCHEMA_BYTES = 64 * 1024;

export function schemaDepth(value: unknown, depth = 0): number {
  if (value === null || typeof value !== 'object') return depth;
  if (depth > MAX_SCHEMA_DEPTH) return depth;
  const children = Array.isArray(value) ? value : Object.values(value as Record<string, unknown>);
  let max = depth;
  for (const child of children) max = Math.max(max, schemaDepth(child, depth + 1));
  return max;
}

export function toolBundlesOf(tools: readonly { bundle: string | null }[]): string[] {
  return [...new Set(tools.map((t) => t.bundle).filter((b): b is string => b !== null))];
}

export interface ToolLibraryStore {
  list(workspaceId: string, applicationId?: string): Promise<StoredTool[]>;
  get(workspaceId: string, toolId: string, version: string): Promise<StoredTool | null>;
  insert(input: {
    workspaceId: string;
    write: ToolWrite;
    nowMs: number;
  }): Promise<StoredTool | 'conflict'>;
}

export interface ToolLibraryServiceDeps {
  readonly store: ToolLibraryStore;
  readonly getMembership: (
    workspaceId: string,
    accountId: string,
  ) => Promise<{ role: 'owner' | 'admin' | 'developer' | 'viewer'; status: string } | null>;
}

export interface ToolLibraryService {
  list(
    actorAccountId: string,
    workspaceId: string,
    applicationId?: string,
  ): Promise<ToolResult<StoredTool[]>>;
  create(
    actorAccountId: string,
    workspaceId: string,
    write: ToolWrite,
  ): Promise<ToolResult<StoredTool>>;
}

export function createToolLibraryService(deps: ToolLibraryServiceDeps): ToolLibraryService {
  async function membership(actorAccountId: string, workspaceId: string) {
    const found = await deps.getMembership(workspaceId, actorAccountId);
    if (!found || found.status !== 'active')
      return fail<never>('FORBIDDEN', 'not a member of this workspace');
    return { ok: true as const, value: found };
  }

  return {
    async list(actorAccountId, workspaceId, applicationId) {
      const member = await membership(actorAccountId, workspaceId);
      if (!member.ok) return member;
      if (!can(member.value.role, 'tool:read')) return fail('FORBIDDEN', 'role cannot read tools');
      return { ok: true, value: await deps.store.list(workspaceId, applicationId) };
    },

    async create(actorAccountId, workspaceId, write) {
      const member = await membership(actorAccountId, workspaceId);
      if (!member.ok) return member;
      if (!can(member.value.role, 'tool:write'))
        return fail('FORBIDDEN', 'role cannot write tools');
      if (write.toolId.trim().length === 0 || write.toolId.length > 128) {
        return fail('INVALID_REQUEST', 'toolId must be 1-128 characters');
      }
      if (write.description.trim().length === 0 || write.description.length > 4000) {
        return fail('INVALID_REQUEST', 'description must be 1-4000 characters');
      }
      if (!['read', 'write', 'external'].includes(write.sideEffect)) {
        return fail('INVALID_REQUEST', 'sideEffect must be read, write or external');
      }
      const serialized = JSON.stringify(write.inputSchema ?? {});
      if (serialized.length > MAX_SCHEMA_BYTES) {
        return fail('INVALID_REQUEST', 'inputSchema exceeds the size bound');
      }
      if (schemaDepth(write.inputSchema ?? {}) > MAX_SCHEMA_DEPTH) {
        return fail('INVALID_REQUEST', 'inputSchema exceeds the depth bound');
      }
      const created = await deps.store.insert({
        workspaceId,
        write: { ...write, essential: write.essential ?? false, bundle: write.bundle ?? null },
        nowMs: Date.now(),
      });
      if (created === 'conflict') {
        return fail('CONFLICT', 'a tool with that id and version already exists');
      }
      return { ok: true, value: created };
    },
  };
}

/** PostgreSQL adapter for the tool library (FE022). */ export function createToolLibraryStore(
  pool: pg.Pool,
): ToolLibraryStore {
  function map(row: Record<string, unknown>): StoredTool {
    return {
      toolId: row['tool_id'] as string,
      workspaceId: row['tenant_id'] as string,
      applicationId: (row['application_id'] as string | null) ?? null,
      version: row['version'] as string,
      description: row['description'] as string,
      inputSchema: row['input_schema'] as Record<string, unknown>,
      sideEffect: row['side_effect'] as StoredTool['sideEffect'],
      essential: (row['essential'] as boolean) ?? false,
      bundle: (row['bundle'] as string | null) ?? null,
      createdAt: row['created_at'] as Date,
    };
  }
  return {
    async list(workspaceId, applicationId) {
      const result = await pool.query(
        `SELECT * FROM tools.tool_definitions
          WHERE tenant_id = $1 AND ($2::text IS NULL OR application_id = $2)
          ORDER BY tool_id ASC, version ASC`,
        [workspaceId, applicationId ?? null],
      );
      return result.rows.map((row) => map(row as Record<string, unknown>));
    },
    async get(workspaceId, toolId, version) {
      const result = await pool.query(
        `SELECT * FROM tools.tool_definitions WHERE tenant_id = $1 AND tool_id = $2 AND version = $3`,
        [workspaceId, toolId, version],
      );
      const row = result.rows[0] as Record<string, unknown> | undefined;
      return row ? map(row) : null;
    },
    async insert(input) {
      try {
        const result = await pool.query(
          `INSERT INTO tools.tool_definitions
             (id, tenant_id, application_id, tool_id, version, description, input_schema, side_effect, essential, bundle, created_at)
           VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, to_timestamp($11 / 1000.0))
           RETURNING *`,
          [
            `tool_${randomUUID().replace(/-/g, '').slice(0, 16)}`,
            input.workspaceId,
            input.write.applicationId ?? null,
            input.write.toolId,
            input.write.version,
            input.write.description,
            JSON.stringify(input.write.inputSchema ?? {}),
            input.write.sideEffect,
            input.write.essential ?? false,
            input.write.bundle ?? null,
            input.nowMs,
          ],
        );
        return map(result.rows[0] as Record<string, unknown>);
      } catch (error) {
        if ((error as { code?: string }).code === '23505') return 'conflict';
        throw error;
      }
    },
  };
}

void ({} as ToolDefinition);

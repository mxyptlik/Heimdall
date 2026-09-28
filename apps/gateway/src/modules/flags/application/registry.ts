// Feature-registry application service (FE069). Loads declarations and rules,
// evaluates for a trusted context (which the server derives, never the client),
// and exposes the safe projection plus operator mutation with history.
import {
  evaluateAll,
  toSafeProjection,
  type EvaluationReport,
  type FlagDecision,
  type FlagDeclaration,
  type FlagRule,
  type TrustedContext,
} from '../domain/flags.js';
import type { FlagStore } from '../adapters/postgres.js';

export type FlagErrorCode = 'FORBIDDEN' | 'INVALID_REQUEST' | 'PROTECTED';

export type FlagResult<T> =
  | { readonly ok: true; readonly value: T }
  | {
      readonly ok: false;
      readonly error: { code: FlagErrorCode; message: string; retryable: boolean };
    };

function fail<T>(code: FlagErrorCode, message: string): FlagResult<T> {
  return { ok: false, error: { code, message, retryable: false } };
}

export interface FlagRegistryDeps {
  readonly store: FlagStore;
  /** Operator authority check; the caller passes only an authenticated id. */
  readonly isOperator: (actorAccountId: string) => Promise<boolean> | boolean;
}

export interface FlagProjection {
  readonly revision: string;
  readonly flags: readonly { flagId: string; enabled: boolean; source: string; reason: string }[];
}

export interface FlagRegistry {
  /** Evaluate for a trusted context. The context comes from the server side only. */
  evaluate(
    context: TrustedContext,
  ): Promise<{ projection: FlagProjection; report: EvaluationReport }>;
  /** A single flag decision, for enforcement points. Fail-closed on unknown flags. */
  isEnabled(flagId: string, context: TrustedContext): Promise<boolean>;
  listDeclarations(): Promise<FlagDeclaration[]>;
  listRules(flagId?: string): Promise<FlagRule[]>;
  preview(flagId: string, context: TrustedContext): Promise<FlagDecision | null>;
  setRule(input: {
    actorAccountId: string;
    flagId: string;
    scope: FlagRule['scope'];
    scopeId: string | null;
    enabled: boolean;
    reason: string;
  }): Promise<FlagResult<FlagRule>>;
  history(flagId: string): Promise<FlagRule[]>;
}

export function createFlagRegistry(deps: FlagRegistryDeps): FlagRegistry {
  async function load() {
    const [declarations, rules, revision] = await Promise.all([
      deps.store.listDeclarations(),
      deps.store.listRules(),
      deps.store.revisionToken(),
    ]);
    return { declarations, rules, revision };
  }

  return {
    async evaluate(context) {
      const { declarations, rules, revision } = await load();
      const report = evaluateAll(declarations, rules, context);
      return { projection: toSafeProjection(report, revision), report };
    },

    async isEnabled(flagId, context) {
      const { declarations, rules } = await load();
      const report = evaluateAll(declarations, rules, context);
      const decision = report.decisions.find((d) => d.flagId === flagId);
      // An undeclared flag is disabled: new call sites cannot enable a capability
      // by naming a flag that the registry does not know.
      return decision?.enabled === true;
    },

    async listDeclarations() {
      return (await load()).declarations;
    },

    async listRules(flagId) {
      return deps.store.listRules(flagId);
    },

    async preview(flagId, context) {
      const { declarations, rules } = await load();
      const declaration = declarations.find((d) => d.flagId === flagId);
      if (!declaration) return null;
      return evaluateAll([declaration], rules, context).decisions[0] ?? null;
    },

    async setRule(input) {
      if (!(await deps.isOperator(input.actorAccountId))) {
        return fail('FORBIDDEN', 'platform operator authority is required');
      }
      if (input.reason.trim().length < 4) {
        return fail('INVALID_REQUEST', 'a reason is required for every flag change');
      }
      const declarations = await deps.store.listDeclarations();
      const declaration = declarations.find((d) => d.flagId === input.flagId);
      if (!declaration) return fail('INVALID_REQUEST', `unknown flag ${input.flagId}`);
      if (declaration.protected && !input.enabled) {
        // Refuse at the source: a safety invariant cannot be disabled by a rule.
        return fail('PROTECTED', `${input.flagId} is a safety invariant and cannot be disabled`);
      }
      if (
        (input.scope === 'tenant' || input.scope === 'region' || input.scope === 'user') &&
        !input.scopeId
      ) {
        return fail('INVALID_REQUEST', `scope ${input.scope} requires a scopeId`);
      }
      const rule = await deps.store.putRule({
        flagId: input.flagId,
        scope: input.scope,
        scopeId: input.scopeId,
        enabled: input.enabled,
        reason: input.reason,
        actor: input.actorAccountId,
      });
      return { ok: true, value: rule };
    },

    async history(flagId) {
      return deps.store.history(flagId);
    },
  };
}

/**
 * The declarations this build ships. Every capability that has an enforcement
 * point must appear here; the coverage test asserts that. Safety invariants are
 * `protected: true` and can never be disabled.
 */
export function defaultDeclarations(): FlagDeclaration[] {
  return [
    {
      flagId: 'public-site',
      owner: 'frontend',
      description: 'Public marketing site and documentation',
      defaultEnabled: true,
      protected: false,
      dependencies: [],
      enforcementPoints: ['web'],
    },
    {
      flagId: 'console',
      owner: 'frontend',
      description: 'Customer console (applications, keys, policies)',
      defaultEnabled: true,
      protected: false,
      dependencies: [],
      enforcementPoints: ['console/v1'],
    },
    {
      flagId: 'live-invocation',
      owner: 'gateway',
      description: 'Live model invocation under real budget',
      defaultEnabled: true,
      protected: false,
      dependencies: ['console'],
      enforcementPoints: ['POST /v1/invocations'],
    },
    {
      flagId: 'mock-billing',
      owner: 'billing',
      description: 'Demo billing sandbox (no real payment)',
      defaultEnabled: true,
      protected: false,
      dependencies: ['console'],
      enforcementPoints: ['console/v1/billing'],
    },
    {
      flagId: 'platform-funded-inference',
      owner: 'platform',
      description: 'Platform-funded inference (separate credentials and ledger)',
      defaultEnabled: false,
      protected: false,
      dependencies: ['live-invocation'],
      enforcementPoints: ['console/v1/connections'],
    },
    {
      flagId: 'byok-connections',
      owner: 'platform',
      description: 'Customer provider connections using their own keys',
      defaultEnabled: true,
      protected: false,
      dependencies: ['console'],
      enforcementPoints: ['console/v1/connections'],
    },
    {
      flagId: 'open-registration',
      owner: 'platform',
      description: 'Open signup (default is invite-only)',
      defaultEnabled: false,
      protected: false,
      dependencies: [],
      enforcementPoints: ['/console/v1/auth'],
    },
    {
      flagId: 'apple-signin',
      owner: 'platform',
      description: 'Optional Apple sign-in (initially disabled)',
      defaultEnabled: false,
      protected: false,
      dependencies: [],
      enforcementPoints: ['/console/v1/auth'],
    },
    // Safety invariants: always enabled, never disablable.
    {
      flagId: 'tenant-isolation',
      owner: 'security',
      description: 'Tenant isolation (safety invariant)',
      defaultEnabled: true,
      protected: true,
      dependencies: [],
      enforcementPoints: ['all'],
    },
    {
      flagId: 'budget-integrity',
      owner: 'security',
      description: 'Budget and accounting integrity (safety invariant)',
      defaultEnabled: true,
      protected: true,
      dependencies: [],
      enforcementPoints: ['all'],
    },
    {
      flagId: 'authorization',
      owner: 'security',
      description: 'Server-side authorization (safety invariant)',
      defaultEnabled: true,
      protected: true,
      dependencies: [],
      enforcementPoints: ['all'],
    },
  ];
}

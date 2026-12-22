// Feature-registry domain (FE069). A capability is declared once with a flag id,
// its owner, its default, its dependencies and where it is enforced. Evaluation
// is deny-wins across scopes and every dependency is evaluated too. Flags can
// never disable a safety invariant: a `protected` capability resolves to enabled
// regardless of any rule, and the resolver reports the attempt.
export type FlagScope = 'platform' | 'region' | 'tenant' | 'user';

export interface FlagDeclaration {
  readonly flagId: string;
  readonly owner: string;
  readonly description: string;
  readonly defaultEnabled: boolean;
  /** A protected capability is an invariant and cannot be turned off. */
  readonly protected: boolean;
  readonly dependencies: readonly string[];
  readonly enforcementPoints: readonly string[];
}

export interface FlagRule {
  readonly flagId: string;
  readonly scope: FlagScope;
  readonly scopeId: string | null;
  readonly enabled: boolean;
  readonly reason: string;
  readonly revision: number;
}

export interface TrustedContext {
  readonly platform: boolean;
  readonly region?: string | null;
  readonly tenantId?: string | null;
  readonly userId?: string | null;
}

export interface FlagDecision {
  readonly flagId: string;
  readonly enabled: boolean;
  readonly source: FlagScope | 'default' | 'protected';
  readonly reason: string;
  /** Set when a rule tried to disable a protected capability. */
  readonly blockedByProtection?: boolean;
}

export interface EvaluationReport {
  readonly decisions: readonly FlagDecision[];
  /** True when any rule attempted to disable a protected capability. */
  readonly protectionViolations: readonly string[];
}

const SCOPE_ORDER: readonly FlagScope[] = ['user', 'tenant', 'region', 'platform'];

function matchesScope(rule: FlagRule, scope: FlagScope, context: TrustedContext): boolean {
  switch (scope) {
    case 'platform':
      return true;
    case 'region':
      return rule.scopeId !== null && rule.scopeId === context.region;
    case 'tenant':
      return rule.scopeId !== null && rule.scopeId === context.tenantId;
    case 'user':
      return rule.scopeId !== null && rule.scopeId === context.userId;
  }
}

/**
 * Evaluate one flag. Any applicable explicit disable wins over any enable; a
 * protected capability always resolves enabled. Dependencies are NOT resolved
 * here — `evaluateAll` resolves them after computing every flag's own decision.
 */
export function decideFlag(
  declaration: FlagDeclaration,
  rules: readonly FlagRule[],
  context: TrustedContext,
): FlagDecision {
  const applicable = SCOPE_ORDER.flatMap((scope) =>
    rules.filter(
      (rule) =>
        rule.flagId === declaration.flagId &&
        rule.scope === scope &&
        matchesScope(rule, scope, context),
    ),
  );
  const disable = applicable.find((rule) => !rule.enabled);
  const enable = applicable.find((rule) => rule.enabled);
  const chosen = disable ?? enable;
  if (declaration.protected) {
    // Deny-wins cannot weaken an invariant. Report the attempt so it is auditable.
    return {
      flagId: declaration.flagId,
      enabled: true,
      source: 'protected',
      reason: 'safety invariant; always enabled',
      ...(disable ? { blockedByProtection: true } : {}),
    };
  }
  if (chosen) {
    return {
      flagId: declaration.flagId,
      enabled: chosen.enabled,
      source: chosen.scope,
      reason: chosen.reason,
    };
  }
  return {
    flagId: declaration.flagId,
    enabled: declaration.defaultEnabled,
    source: 'default',
    reason: declaration.defaultEnabled ? 'declared default on' : 'declared default off',
  };
}

/**
 * Evaluate every declared flag for a trusted context, then apply dependencies:
 * a flag whose dependency is disabled is itself disabled (a capability cannot be
 * on while a capability it requires is off). Dependency cycles are treated as
 * disabled to fail closed.
 */
export function evaluateAll(
  declarations: readonly FlagDeclaration[],
  rules: readonly FlagRule[],
  context: TrustedContext,
): EvaluationReport {
  const byId = new Map(declarations.map((d) => [d.flagId, d]));
  const base = new Map<string, FlagDecision>();
  for (const declaration of declarations) {
    base.set(declaration.flagId, decideFlag(declaration, rules, context));
  }

  const resolving = new Set<string>();
  const resolved = new Map<string, FlagDecision>();
  function resolve(flagId: string): FlagDecision {
    const cached = resolved.get(flagId);
    if (cached) return cached;
    const own = base.get(flagId) ?? {
      flagId,
      enabled: false,
      source: 'default' as const,
      reason: 'undeclared flag',
    };
    if (resolving.has(flagId)) {
      const cyclic: FlagDecision = {
        flagId,
        enabled: false,
        source: own.source,
        reason: 'dependency cycle; disabled to fail closed',
      };
      resolved.set(flagId, cyclic);
      return cyclic;
    }
    resolving.add(flagId);
    let enabled = own.enabled;
    let reason = own.reason;
    for (const dependency of byId.get(flagId)?.dependencies ?? []) {
      const dependencyDecision = resolve(dependency);
      if (!dependencyDecision.enabled) {
        enabled = false;
        reason = `disabled: dependency ${dependency} is off`;
      }
    }
    resolving.delete(flagId);
    const decision: FlagDecision = { ...own, enabled, reason };
    resolved.set(flagId, decision);
    return decision;
  }

  const decisions: FlagDecision[] = [];
  const violations: string[] = [];
  for (const declaration of declarations) {
    const decision = resolve(declaration.flagId);
    decisions.push(decision);
    if (decision.blockedByProtection) violations.push(declaration.flagId);
  }
  return { decisions, protectionViolations: violations };
}

/** Safe client projection: an id, the effective decision, its source and a reason. */
export function toSafeProjection(report: EvaluationReport, revision: string) {
  return {
    revision,
    flags: report.decisions.map((decision) => ({
      flagId: decision.flagId,
      enabled: decision.enabled,
      source: decision.source,
      reason: decision.reason,
    })),
  };
}

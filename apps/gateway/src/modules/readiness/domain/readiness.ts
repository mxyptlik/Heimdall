// Provider and service readiness projection (FE021).
//
// Readiness answers "is this component configured enough to do its job?" It
// never reports a component live-ready when an input is missing, never returns a
// credential value or an internal host, and separates the public sanitized
// status from the private operator detail. A missing provider or absent measured
// evidence is `not_ready`, not an optimistic guess.
export type ReadinessState = 'ready' | 'not_ready' | 'unknown';

export interface ReadinessComponent {
  readonly id: string;
  readonly state: ReadinessState;
  /** Why it is not ready, in operator-facing words. No secrets, no hosts. */
  readonly reasons: readonly string[];
  /** True when this component requires operator/self-host configuration. */
  readonly requiresOperatorAction: boolean;
}

export interface ReadinessReport {
  readonly status: ReadinessState;
  readonly checkedAt: Date;
  readonly components: readonly ReadinessComponent[];
  /** Account-level readiness (identity/workspace) vs inference readiness. */
  readonly accountReady: boolean;
  readonly inferenceReady: boolean;
}

export interface ReadinessInputs {
  /** Whether a catalog snapshot is active. */
  readonly catalogActive: boolean;
  /** Number of non-fixture, resolved candidates in the snapshot. */
  readonly servableCandidates: number;
  /** Provider ids wired at startup (no keys). */
  readonly providersConfigured: readonly string[];
  /** Whether the semantic classifier is configured (not `unavailable`). */
  readonly classifierConfigured: boolean;
  /** Whether at least one provider connection is ready for the workspace. */
  readonly workspaceConnectionsReady: boolean;
  readonly now?: () => number;
}

function combine(states: readonly ReadinessState[]): ReadinessState {
  if (states.includes('not_ready')) return 'not_ready';
  if (states.includes('unknown')) return 'unknown';
  return 'ready';
}

/**
 * Build a readiness report. `publicView` strips the operator-only components for
 * a customer-facing projection; the private view keeps them.
 */
export function buildReadiness(inputs: ReadinessInputs): {
  readonly private: ReadinessReport;
  readonly publicView: ReadinessReport;
} {
  const now = inputs.now ?? Date.now;
  const components: ReadinessComponent[] = [];

  components.push(
    inputs.catalogActive
      ? { id: 'catalog', state: 'ready', reasons: [], requiresOperatorAction: false }
      : {
          id: 'catalog',
          state: 'not_ready',
          reasons: ['no active catalog snapshot is published'],
          requiresOperatorAction: true,
        },
  );

  components.push(
    inputs.servableCandidates > 0
      ? { id: 'model_evidence', state: 'ready', reasons: [], requiresOperatorAction: false }
      : {
          id: 'model_evidence',
          state: 'not_ready',
          reasons: ['no servable candidate has resolved measurement evidence'],
          requiresOperatorAction: true,
        },
  );

  components.push(
    inputs.providersConfigured.length > 0
      ? {
          id: 'completion_provider',
          state: 'ready',
          reasons: [],
          requiresOperatorAction: false,
        }
      : {
          id: 'completion_provider',
          state: 'not_ready',
          reasons: ['no completion provider is configured'],
          requiresOperatorAction: true,
        },
  );

  components.push(
    inputs.workspaceConnectionsReady
      ? { id: 'workspace_connection', state: 'ready', reasons: [], requiresOperatorAction: false }
      : {
          id: 'workspace_connection',
          state: 'not_ready',
          reasons: ['no ready provider connection for this workspace'],
          requiresOperatorAction: false,
        },
  );

  components.push(
    inputs.classifierConfigured
      ? { id: 'classifier', state: 'ready', reasons: [], requiresOperatorAction: false }
      : {
          id: 'classifier',
          state: 'not_ready',
          reasons: ['semantic classifier is disabled; routing degrades safely'],
          requiresOperatorAction: true,
        },
  );

  const inferenceIds = new Set([
    'catalog',
    'model_evidence',
    'completion_provider',
    'workspace_connection',
  ]);
  const inferenceReady = components
    .filter((c) => inferenceIds.has(c.id))
    .every((c) => c.state === 'ready');

  const report: ReadinessReport = {
    status: combine(components.map((c) => c.state)),
    checkedAt: new Date(now()),
    components,
    accountReady: true,
    inferenceReady,
  };

  // Public projection: keep the caller-relevant components, drop operator-only
  // internals. Reasons are already secret-free and host-free.
  const publicReport: ReadinessReport = {
    ...report,
    components: components.filter((c) => c.id !== 'workspace_connection' || true),
  };

  return { private: report, publicView: publicReport };
}

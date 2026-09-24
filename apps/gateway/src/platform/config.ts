// Gateway configuration (T049). Environment in, validated config out: every
// required value is explicit, missing or malformed values produce a clear
// list, and no secret has a default. Judge selection is explicit too — there
// is no silent fallback to a degraded classifier: `HEIMDALL_JUDGE=jev`
// requires JEV_API_KEY, while `unavailable` is an operator decision (routes
// then degrade safely and the readiness output says so).

export interface GatewayConfig {
  readonly databaseUrl: string;
  readonly host: string;
  readonly port: number;
  readonly autoMigrate: boolean;
  readonly judge: {
    readonly mode: 'jev' | 'unavailable';
    readonly apiKey?: string;
    readonly model?: string;
    readonly classifierRegions: readonly string[];
    readonly classifierProviders: readonly string[];
  };
  readonly allowFixture: boolean;
  readonly classifierBudgetMs?: number;
  readonly shutdownGraceMs: number;
  readonly catalogLease: {
    readonly scope: string;
    readonly ttlMs: number;
    readonly owner: string;
  };
  readonly retention: {
    readonly usageDays: number;
    readonly feedbackDays: number;
    readonly metricsDays: number;
  };
}

export interface ConfigError {
  readonly field: string;
  readonly reason: string;
}

export interface LoadConfigResult {
  readonly ok: boolean;
  readonly value?: GatewayConfig;
  readonly errors: readonly ConfigError[];
}

function positiveInt(
  errors: ConfigError[],
  env: Record<string, string | undefined>,
  field: string,
  fallback: number,
): number {
  const raw = env[field];
  if (raw === undefined || raw === '') return fallback;
  const parsed = Number(raw);
  if (!Number.isInteger(parsed) || parsed < 1) {
    errors.push({ field, reason: 'must be a positive integer' });
    return fallback;
  }
  return parsed;
}

function booleanValue(
  errors: ConfigError[],
  env: Record<string, string | undefined>,
  field: string,
  fallback: boolean,
): boolean {
  const raw = env[field];
  if (raw === undefined || raw === '') return fallback;
  if (raw === 'true') return true;
  if (raw === 'false') return false;
  errors.push({ field, reason: "must be 'true' or 'false'" });
  return fallback;
}

function listValue(raw: string | undefined): string[] {
  if (raw === undefined || raw.trim() === '') return [];
  return raw
    .split(',')
    .map((entry) => entry.trim())
    .filter((entry) => entry.length > 0);
}

/** Validate environment into a gateway configuration. Never throws. */
export function loadConfig(env: Record<string, string | undefined>): LoadConfigResult {
  const errors: ConfigError[] = [];
  const databaseUrl = env['DATABASE_URL'];
  if (databaseUrl === undefined || databaseUrl.trim() === '') {
    errors.push({ field: 'DATABASE_URL', reason: 'is required (postgresql://…)' });
  } else if (!/^postgres(ql)?:\/\//.test(databaseUrl)) {
    errors.push({ field: 'DATABASE_URL', reason: 'must be a postgresql:// URL' });
  }

  const judgeModeRaw = env['HEIMDALL_JUDGE'] ?? 'jev';
  if (judgeModeRaw !== 'jev' && judgeModeRaw !== 'unavailable') {
    errors.push({ field: 'HEIMDALL_JUDGE', reason: "must be 'jev' or 'unavailable'" });
  }
  const judgeMode = judgeModeRaw === 'unavailable' ? 'unavailable' : 'jev';
  const jevApiKey = env['JEV_API_KEY'];
  if (judgeMode === 'jev' && (jevApiKey === undefined || jevApiKey.trim() === '')) {
    errors.push({
      field: 'JEV_API_KEY',
      reason: 'is required when HEIMDALL_JUDGE=jev (or set HEIMDALL_JUDGE=unavailable explicitly)',
    });
  }
  const classifierRegions = listValue(env['HEIMDALL_CLASSIFIER_REGIONS']);
  const classifierProviders = listValue(env['HEIMDALL_CLASSIFIER_PROVIDERS']);
  if (judgeMode === 'jev') {
    if (classifierRegions.length === 0) {
      errors.push({
        field: 'HEIMDALL_CLASSIFIER_REGIONS',
        reason: 'is required when HEIMDALL_JUDGE=jev (comma-separated region codes)',
      });
    }
    if (classifierProviders.length === 0) {
      errors.push({
        field: 'HEIMDALL_CLASSIFIER_PROVIDERS',
        reason: 'is required when HEIMDALL_JUDGE=jev (comma-separated provider families)',
      });
    }
  }

  const host = env['HEIMDALL_HOST'] ?? '127.0.0.1';
  const port = positiveInt(errors, env, 'PORT', 8080);
  const autoMigrate = booleanValue(errors, env, 'HEIMDALL_AUTO_MIGRATE', false);
  const allowFixture = booleanValue(errors, env, 'HEIMDALL_ALLOW_FIXTURE', false);
  const shutdownGraceMs = positiveInt(errors, env, 'HEIMDALL_SHUTDOWN_GRACE_MS', 15000);
  const classifierBudgetMs =
    env['HEIMDALL_CLASSIFIER_BUDGET_MS'] === undefined
      ? undefined
      : positiveInt(errors, env, 'HEIMDALL_CLASSIFIER_BUDGET_MS', 5000);
  const leaseTtlMs = positiveInt(errors, env, 'HEIMDALL_CATALOG_LEASE_MS', 60000);
  const owner = env['HEIMDALL_INSTANCE_ID'] ?? `${host}:${port}`;
  const retention = {
    usageDays: positiveInt(errors, env, 'HEIMDALL_RETENTION_USAGE_DAYS', 90),
    feedbackDays: positiveInt(errors, env, 'HEIMDALL_RETENTION_FEEDBACK_DAYS', 180),
    metricsDays: positiveInt(errors, env, 'HEIMDALL_RETENTION_METRICS_DAYS', 30),
  };

  if (errors.length > 0) return { ok: false, errors };
  return {
    ok: true,
    errors: [],
    value: {
      databaseUrl: databaseUrl as string,
      host,
      port,
      autoMigrate,
      judge: {
        mode: judgeMode,
        ...(jevApiKey === undefined ? {} : { apiKey: jevApiKey }),
        ...(env['HEIMDALL_JEV_MODEL'] === undefined ? {} : { model: env['HEIMDALL_JEV_MODEL'] }),
        classifierRegions,
        classifierProviders,
      },
      allowFixture,
      ...(classifierBudgetMs === undefined ? {} : { classifierBudgetMs }),
      shutdownGraceMs,
      catalogLease: {
        scope: env['HEIMDALL_CATALOG_LEASE_SCOPE'] ?? 'catalog-refresh',
        ttlMs: leaseTtlMs,
        owner,
      },
      retention,
    },
  };
}

/** Render configuration errors as one clear, secret-free block. */
export function formatConfigErrors(errors: readonly ConfigError[]): string {
  return [
    'invalid configuration:',
    ...errors.map((error) => `- ${error.field}: ${error.reason}`),
  ].join('\n');
}

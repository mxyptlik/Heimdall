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
  readonly environment: string;
  readonly providers: {
    readonly openrouterApiKey?: string;
    readonly openaiApiKey?: string;
    readonly openaiBaseUrl?: string;
    readonly anthropicApiKey?: string;
    readonly compatibleBaseUrl?: string;
    readonly compatibleApiKey?: string;
  };
  /** Explicit compatibility metadata; when absent the compat endpoints refuse. */
  readonly compat?: {
    readonly policyRef: string;
    readonly applicationProfile?: 'coding-agent' | 'chat' | 'rag';
  };
  /** Prepared-route token signing (FE026). Absent means prepared-token invocation refuses. */
  readonly preparedTokenSecret?: string;
  readonly preparedTokenTtlMs: number;
  /** Explicit platform operator account IDs, in addition to verified bootstrap emails. */
  readonly operatorAccountIds: readonly string[];
  /** Verified identities allowed to create the initial platform operator account. */
  readonly operatorBootstrapEmails: readonly string[];
  /** Wrapping key for customer connection secrets (FE070). Names are config, never values. */
  readonly connectionSecretKeyId: string;
  readonly connectionSecretMaterial?: string;
  /** Configured support mailbox (FE066). Absent means notifications are suppressed. */
  readonly supportRecipient?: string;
  /** Product analytics (FE059). Default off; first-party only. */
  readonly analyticsEnabled: boolean;
  readonly identity: {
    readonly mode: 'disabled' | 'local-test' | 'oidc';
    readonly issuer?: string;
    readonly clientId?: string;
    readonly clientSecret?: string;
    readonly redirectUri?: string;
    readonly callbackUri?: string;
    readonly allowedReturnOrigins: readonly string[];
    readonly cookieSecure: boolean;
  };
  readonly auth: {
    readonly challengeSecret?: string;
    readonly passwordEnabled: boolean;
    readonly emailDelivery: 'console' | 'disabled';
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

  // Identity (FE015). Disabled unless explicitly configured; the local test
  // issuer is rejected in production; a real OIDC adapter requires its settings.
  const environment = env['HEIMDALL_ENVIRONMENT'] ?? 'development';
  const identityModeRaw = env['HEIMDALL_IDENTITY'] ?? 'disabled';
  if (
    identityModeRaw !== 'disabled' &&
    identityModeRaw !== 'local-test' &&
    identityModeRaw !== 'oidc'
  ) {
    errors.push({
      field: 'HEIMDALL_IDENTITY',
      reason: "must be 'disabled', 'local-test' or 'oidc'",
    });
  }
  const identityMode =
    identityModeRaw === 'local-test' || identityModeRaw === 'oidc' ? identityModeRaw : 'disabled';
  if (identityMode === 'local-test' && environment === 'production') {
    errors.push({
      field: 'HEIMDALL_IDENTITY',
      reason: 'local-test is not allowed when HEIMDALL_ENVIRONMENT=production',
    });
  }
  const identityIssuer = env['HEIMDALL_OIDC_ISSUER'];
  const identityClientId = env['HEIMDALL_OIDC_CLIENT_ID'];
  const identityRedirectUri = env['HEIMDALL_OIDC_REDIRECT_URI'];
  const identityCallbackUri = env['HEIMDALL_OIDC_CALLBACK_URI'];
  if (identityMode === 'oidc') {
    if (!identityIssuer)
      errors.push({
        field: 'HEIMDALL_OIDC_ISSUER',
        reason: 'is required when HEIMDALL_IDENTITY=oidc',
      });
    if (!identityClientId)
      errors.push({
        field: 'HEIMDALL_OIDC_CLIENT_ID',
        reason: 'is required when HEIMDALL_IDENTITY=oidc',
      });
    if (!identityRedirectUri) {
      errors.push({
        field: 'HEIMDALL_OIDC_REDIRECT_URI',
        reason: 'is required when HEIMDALL_IDENTITY=oidc',
      });
    }
  }
  const identity = {
    mode: identityMode,
    ...(identityIssuer === undefined ? {} : { issuer: identityIssuer }),
    ...(identityClientId === undefined ? {} : { clientId: identityClientId }),
    ...(env['HEIMDALL_OIDC_CLIENT_SECRET'] === undefined
      ? {}
      : { clientSecret: env['HEIMDALL_OIDC_CLIENT_SECRET'] }),
    ...(identityRedirectUri === undefined ? {} : { redirectUri: identityRedirectUri }),
    ...(identityCallbackUri === undefined ? {} : { callbackUri: identityCallbackUri }),
    allowedReturnOrigins: listValue(env['HEIMDALL_ALLOWED_RETURN_ORIGINS']),
    cookieSecure: booleanValue(errors, env, 'HEIMDALL_COOKIE_SECURE', environment === 'production'),
  } as GatewayConfig['identity'];
  const passwordEnabled = booleanValue(errors, env, 'HEIMDALL_PASSWORD_AUTH', true);
  const challengeSecret = env['HEIMDALL_AUTH_CHALLENGE_SECRET'];
  if (passwordEnabled && (!challengeSecret || challengeSecret.length < 32))
    errors.push({
      field: 'HEIMDALL_AUTH_CHALLENGE_SECRET',
      reason: 'must contain at least 32 characters when password auth is enabled',
    });
  const emailDeliveryRaw = env['HEIMDALL_EMAIL_DELIVERY'] ?? 'console';
  if (emailDeliveryRaw !== 'console' && emailDeliveryRaw !== 'disabled')
    errors.push({
      field: 'HEIMDALL_EMAIL_DELIVERY',
      reason: "must be 'console' or 'disabled' until an email provider is implemented",
    });
  if (emailDeliveryRaw === 'console' && environment === 'production')
    errors.push({
      field: 'HEIMDALL_EMAIL_DELIVERY',
      reason: 'console code delivery is not allowed in production',
    });

  // Completion providers (FE026). Absent keys mean no provider is wired: the
  // gateway still starts and refuses invocation clearly rather than pretending.
  const providers = {
    ...(env['HEIMDALL_OPENROUTER_API_KEY'] === undefined
      ? {}
      : { openrouterApiKey: env['HEIMDALL_OPENROUTER_API_KEY'] }),
    ...(env['HEIMDALL_OPENAI_API_KEY'] === undefined
      ? {}
      : { openaiApiKey: env['HEIMDALL_OPENAI_API_KEY'] }),
    ...(env['HEIMDALL_OPENAI_BASE_URL'] === undefined
      ? {}
      : { openaiBaseUrl: env['HEIMDALL_OPENAI_BASE_URL'] }),
    ...(env['HEIMDALL_ANTHROPIC_API_KEY'] === undefined
      ? {}
      : { anthropicApiKey: env['HEIMDALL_ANTHROPIC_API_KEY'] }),
    ...(env['HEIMDALL_LOCAL_BASE_URL'] === undefined
      ? {}
      : { compatibleBaseUrl: env['HEIMDALL_LOCAL_BASE_URL'] }),
    ...(env['HEIMDALL_LOCAL_API_KEY'] === undefined
      ? {}
      : { compatibleApiKey: env['HEIMDALL_LOCAL_API_KEY'] }),
  };
  // Compatibility endpoints need an explicit routing reference; they refuse
  // when unset rather than guessing a policy.
  const compatPolicyRef = env['HEIMDALL_COMPAT_POLICY_REF'];
  const compatProfile = env['HEIMDALL_COMPAT_APPLICATION_PROFILE'];
  if (compatProfile !== undefined && !['coding-agent', 'chat', 'rag'].includes(compatProfile)) {
    errors.push({
      field: 'HEIMDALL_COMPAT_APPLICATION_PROFILE',
      reason: "must be 'coding-agent', 'chat' or 'rag'",
    });
  }
  const compat =
    compatPolicyRef === undefined
      ? undefined
      : {
          policyRef: compatPolicyRef,
          ...(compatProfile === undefined
            ? {}
            : { applicationProfile: compatProfile as 'coding-agent' | 'chat' | 'rag' }),
        };

  // Prepared-route token signing (FE026). Without a secret, prepared-token
  // invocation is refused rather than trusted; the TTL is operator-tunable.
  const preparedTokenSecret = env['HEIMDALL_PREPARED_TOKEN_SECRET'];
  const preparedTokenTtlMs = positiveInt(
    errors,
    env,
    'HEIMDALL_PREPARED_TOKEN_TTL_MS',
    5 * 60 * 1000,
  );

  // The founder email is a bootstrap identity only when the provider asserts a
  // verified address. Further platform operators can still be pinned by ID.
  const operatorAccountIds = listValue(env['HEIMDALL_OPERATOR_ACCOUNT_IDS']);
  const operatorBootstrapEmails = listValue(
    env['HEIMDALL_OPERATOR_BOOTSTRAP_EMAILS'] ?? 'favoursam49@gmail.com',
  ).map((email) => email.toLowerCase());

  // Connection secret wrapping (FE070). The material is required only when a
  // connection is created; absence is a clear error at that point, not a silent
  // plaintext fallback.
  const connectionSecretKeyId = env['HEIMDALL_CONNECTION_KEY_ID'] ?? 'k1';
  const connectionSecretMaterial = env['HEIMDALL_CONNECTION_SECRET_MATERIAL'];

  // Support notification recipient (FE066). The founder-nominated support
  // mailbox lives in operator configuration, never in public site content, and
  // the string alone grants no authority. Absent means notifications are
  // suppressed rather than claimed as working.
  const supportRecipient = env['HEIMDALL_SUPPORT_RECIPIENT'];

  // Product analytics (FE059). Off unless explicitly enabled, first-party only,
  // and never a third party by default. Consent is a per-workspace signal the
  // service checks separately, so an operator enabling this does not override a
  // workspace that declined.
  const analyticsEnabled = booleanValue(errors, env, 'HEIMDALL_ANALYTICS_ENABLED', false);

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
      environment,
      identity,
      auth: {
        ...(challengeSecret === undefined ? {} : { challengeSecret }),
        passwordEnabled,
        emailDelivery: emailDeliveryRaw === 'disabled' ? 'disabled' : 'console',
      },
      providers,
      ...(compat === undefined ? {} : { compat }),
      ...(preparedTokenSecret === undefined || preparedTokenSecret.trim() === ''
        ? {}
        : { preparedTokenSecret }),
      preparedTokenTtlMs,
      operatorAccountIds,
      operatorBootstrapEmails,
      connectionSecretKeyId,
      ...(connectionSecretMaterial === undefined ? {} : { connectionSecretMaterial }),
      ...(supportRecipient === undefined ? {} : { supportRecipient }),
      analyticsEnabled,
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

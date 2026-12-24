# Heimdall environment variables

Verified against the current configuration and provider wiring on 2026-09-26.
Use this reference with [the Git Bash startup guide](local-development-git-bash.md).
The gateway is currently TypeScript/Fastify; the approved Python/FastAPI migration follows completion of this build.

## Where configuration is read

- The root `.env` is ignored by Git. Start from `.env.example`; never commit actual keys.
- Docker Compose reads `.env` and passes it to the gateway through `env_file`. Its explicit `environment` entries override the gateway's values from that file.
- A directly launched Node process does not automatically load `.env`. Use Node's `--env-file=.env` option when launching the gateway outside Docker.
- The frontend runs from `apps/web`. Do not assume it reads the root `.env`: export its two variables in the Git Bash terminal that launches Next.js, or use `apps/web/.env.local`.
- SDK and DSH variables are read by the calling application's configuration, not automatically by the SDK. Pass the URL and API key into the SDK constructor.
- For booleans use exactly `true` or `false`. Durations and retention values must be positive integers. Comma-separated lists are trimmed.
- **Unset is not always equivalent to blank.** Comment out unused optional model/base URL/compatibility settings. In particular, `HEIMDALL_COMPAT_APPLICATION_PROFILE=` is invalid, and a blank OpenAI base URL does not select the default endpoint. The startup guide handles these blank settings in existing local files.

## Database and server

| Variable                     | Meaning and format                                                                                                            | Requirement/default                                                                                                                            |
| ---------------------------- | ----------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------- |
| `DATABASE_URL`               | PostgreSQL connection URL, including credentials, host, port, and database. Treat as secret.                                  | Required. Host-local example uses `127.0.0.1:55432/postgres`; Compose overrides this to `postgres:5432/postgres` inside the gateway container. |
| `POSTGRES_PASSWORD`          | Password used to initialize the Compose PostgreSQL container and construct the gateway's container DSN. Use a URL-safe value. | Compose defaults to the disposable local example password. Changing it does not change an already initialized database's password.             |
| `HEIMDALL_HOST`              | Gateway listening address.                                                                                                    | `127.0.0.1`; Compose overrides to `0.0.0.0` inside the container.                                                                              |
| `PORT`                       | Gateway listening port.                                                                                                       | `8080`; Compose explicitly fixes the container port to `8080`. Published ports are configured in `docker-compose.yml`.                         |
| `HEIMDALL_ENVIRONMENT`       | Environment label, used by security checks.                                                                                   | `development`. Use `production` for deployed production; local-test identity and console OTP delivery are refused there.                       |
| `HEIMDALL_AUTO_MIGRATE`      | Apply database migrations at startup.                                                                                         | `false`; local Compose overrides to `true`. Production with multiple replicas should run the separate migration command once.                  |
| `HEIMDALL_ALLOW_FIXTURE`     | Permit synthetic catalog profiles.                                                                                            | `false`; local Compose overrides to `true`. Synthetic profiles are not real provider evidence.                                                 |
| `HEIMDALL_SHUTDOWN_GRACE_MS` | Time to drain work during shutdown, in milliseconds.                                                                          | `15000`; Compose explicitly sets the same value.                                                                                               |

The local stack exposes PostgreSQL at `127.0.0.1:55432` and the gateway at `127.0.0.1:8080`. Container-to-container database traffic uses `postgres:5432`. These addresses are intentionally different.

## Email/password authentication, Google and sessions

| Variable                          | Meaning and format                                                                                                             | Requirement/default                                                                                                                                                                             |
| --------------------------------- | ------------------------------------------------------------------------------------------------------------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `HEIMDALL_PASSWORD_AUTH`          | Enable Heimdall's email/password authentication.                                                                               | `true`. This works even when the external identity mode is `disabled`.                                                                                                                          |
| `HEIMDALL_AUTH_CHALLENGE_SECRET`  | Private HMAC secret protecting verification and recovery challenges. Generate independently from other secrets.                | At least 32 characters when password auth is enabled; no usable default.                                                                                                                        |
| `HEIMDALL_EMAIL_DELIVERY`         | Verification/recovery code delivery mode.                                                                                      | `console` writes codes to gateway logs for development. `disabled` disables delivery. No production email-provider mode is implemented in this setting yet. `console` is refused in production. |
| `HEIMDALL_IDENTITY`               | External identity adapter mode.                                                                                                | `disabled`, `local-test`, or `oidc`; default `disabled`. Use `oidc` for Google. `local-test` is a deterministic development issuer and is refused in production.                                |
| `HEIMDALL_OIDC_ISSUER`            | OIDC issuer used for discovery and token validation.                                                                           | Required in `oidc` mode. Google: `https://accounts.google.com`.                                                                                                                                 |
| `HEIMDALL_OIDC_CLIENT_ID`         | OAuth client ID from the identity provider.                                                                                    | Required in `oidc` mode. It identifies the application; it is not the client secret.                                                                                                            |
| `HEIMDALL_OIDC_CLIENT_SECRET`     | Private OAuth client secret.                                                                                                   | Supply the secret for the Google web application client. Never expose it in the frontend.                                                                                                       |
| `HEIMDALL_OIDC_REDIRECT_URI`      | Configured fallback callback URL; also required by the configuration validator.                                                | For this local frontend set `http://localhost:3000/console/v1/auth/callback`.                                                                                                                   |
| `HEIMDALL_OIDC_CALLBACK_URI`      | Browser-facing callback override used by authorization and callback handling. Takes precedence over the fallback redirect URI. | For this local frontend use the same port-3000 URL. Register that exact URL with Google. Next.js proxies it to the gateway.                                                                     |
| `HEIMDALL_ALLOWED_RETURN_ORIGINS` | Comma-separated origins permitted for absolute post-login return destinations.                                                 | Empty list by default. Same-site paths are supported separately. This is not a general CORS setting.                                                                                            |
| `HEIMDALL_COOKIE_SECURE`          | Whether session cookies require HTTPS.                                                                                         | `true` when environment is `production`, otherwise `false`. Local HTTP testing needs `false`.                                                                                                   |
| `HEIMDALL_LOCAL_TEST_IDENTITIES`  | JSON array of development identities with `provider`, `subject`, `email`, `emailVerified`, `fullName`.                         | Optional; consumed only by the local-test issuer. Not Google configuration.                                                                                                                     |

Use `http://localhost:3000` consistently for browser auth. Mixing browser origins can cause cookie or redirect problems. A password account verifies ownership by entering its emailed/logged OTP; a Google account uses the provider's verified-email claim.

## Platform administrator and support

| Variable                             | Meaning and format                                                                                                                   | Requirement/default                                                                                                                                                            |
| ------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `HEIMDALL_OPERATOR_BOOTSTRAP_EMAILS` | Comma-separated verified email identities that may bootstrap platform administration and are admitted even under invite-only signup. | Defaults to the founder's `favoursam49@gmail.com`. Explicitly empty disables email bootstrap. A typed email without successful authentication and verification grants nothing. |
| `HEIMDALL_OPERATOR_ACCOUNT_IDS`      | Comma-separated existing account IDs granted platform-operator access.                                                               | Empty list by default. Platform operator means platform administrator; it is distinct from a tenant/workspace role.                                                            |
| `HEIMDALL_SUPPORT_RECIPIENT`         | Mailbox configured as the support-notification destination.                                                                          | Optional. It grants no administrator access. Setting a recipient alone does not configure outbound email delivery.                                                             |
| `HEIMDALL_ANALYTICS_ENABLED`         | Enable first-party product analytics collection.                                                                                     | `false`; workspace consent is still required. Mock payments do not become real revenue.                                                                                        |

Signup admission mode, whitelist entries, feature flags, workspace roles and billing limits are management/database settings, not additional environment variables. Configure them through the corresponding management APIs and admin console.

## Classifier/Jev

| Variable                        | Meaning and format                                                                | Requirement/default                                                                                                                                        |
| ------------------------------- | --------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `HEIMDALL_JUDGE`                | Semantic-classifier mode.                                                         | `jev` or `unavailable`. The loader defaults to `jev` when absent; the example and Compose default to explicit `unavailable` for local setup.               |
| `JEV_API_KEY`                   | Private TypeSafe/Jev API credential.                                              | Required when judge mode is `jev`.                                                                                                                         |
| `HEIMDALL_JEV_MODEL`            | Explicit versioned classifier model override.                                     | Omit to use the pinned adapter model `jev-1.13.0`. Do not set a blank override.                                                                            |
| `HEIMDALL_CLASSIFIER_REGIONS`   | Comma-separated actual classifier processing region codes used for egress checks. | Nonempty when judge mode is `jev`; must match the endpoint's known processing locations and the applicable policy. Do not invent regions.                  |
| `HEIMDALL_CLASSIFIER_PROVIDERS` | Comma-separated actual classifier provider families used for egress checks.       | Nonempty when judge mode is `jev`; must match the endpoint metadata and policy.                                                                            |
| `HEIMDALL_CLASSIFIER_BUDGET_MS` | Optional classifier time slice, in milliseconds.                                  | Omitted means no explicit slice. The current loader treats an explicitly blank setting as a `5000` ms slice. Use a positive value if you want it explicit. |

`unavailable` never calls Jev and permits the application's documented degraded behavior. It does not provide real intent classification. Egress configuration describes where data actually goes; it is not permission to manufacture endpoint evidence.

## Inference providers and customer credentials

| Variable                              | Meaning and format                                                                              | Requirement/default                                                                                                                                                                                            |
| ------------------------------------- | ----------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `HEIMDALL_OPENROUTER_API_KEY`         | Gateway deployment credential for OpenRouter inference.                                         | Nonempty value wires provider ID `openrouter`. Optional for account/console-only testing.                                                                                                                      |
| `HEIMDALL_OPENAI_API_KEY`             | Gateway deployment credential for native OpenAI inference.                                      | Nonempty value wires provider ID `openai`.                                                                                                                                                                     |
| `HEIMDALL_OPENAI_BASE_URL`            | Optional OpenAI adapter endpoint, including `/v1`.                                              | Omit for `https://api.openai.com/v1`. Do not leave a blank override when enabling OpenAI.                                                                                                                      |
| `HEIMDALL_LOCAL_BASE_URL`             | Explicit OpenAI-compatible endpoint URL, including `/v1`.                                       | Wires provider ID `openai-compatible` when a URL and key variable are supplied. In Docker, host services commonly use `http://host.docker.internal:PORT/v1`, not container `localhost`.                        |
| `HEIMDALL_LOCAL_API_KEY`              | Credential passed to the compatible endpoint.                                                   | Must be defined when enabling that endpoint. An empty string is currently accepted for endpoints that do not need authentication; check the endpoint's behavior.                                               |
| `HEIMDALL_ANTHROPIC_API_KEY`          | Native Anthropic credential slot recognized by configuration.                                   | **No native Anthropic adapter is currently wired by `buildProviders`.** This variable alone does not enable Anthropic. Anthropic models can instead use OpenRouter when the matching model profile is present. |
| `HEIMDALL_CONNECTION_KEY_ID`          | Label identifying the wrapping key for stored customer connection secrets.                      | `k1`. Not itself a secret.                                                                                                                                                                                     |
| `HEIMDALL_CONNECTION_SECRET_MATERIAL` | Private material used to derive the AES-256-GCM wrapping key for customer provider credentials. | Required when storing/using those connections; the secret-store implementation rejects material shorter than 16 trimmed characters. Generate a strong random value; the setup guide generates 48 random bytes. |

Keep the connection wrapping secret stable and backed up. Changing it without an implemented migration/key-ring strategy can make stored credentials unreadable; changing only its ID does not perform rotation. Account screens and storage for connections do not by themselves prove that customer credentials are used by the live inference dispatch. Verify that path before claiming BYOK readiness.

Provider keys do not populate the model catalog, establish benchmark evidence, publish a policy, or enforce the founder's USD 2 live-test cap. Those are separate setup and verification tasks. Live spending protection is not guaranteed by a pilot environment variable.

## Compatibility and prepared routes

| Variable                              | Meaning and format                                                                                | Requirement/default                                                                                                  |
| ------------------------------------- | ------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------- |
| `HEIMDALL_COMPAT_POLICY_REF`          | Explicit policy reference for OpenAI-compatible `/v1/chat/completions` and `/v1/responses` calls. | Omit until a real published policy exists. Native SDK requests carry their own policy reference.                     |
| `HEIMDALL_COMPAT_APPLICATION_PROFILE` | Default application profile for compatibility endpoints.                                          | If set, exactly `coding-agent`, `chat`, or `rag`. Blank is invalid.                                                  |
| `HEIMDALL_PREPARED_TOKEN_SECRET`      | Private signing secret for prepared-route tokens.                                                 | Without a nonblank secret, prepared-token invocation refuses. Generate independently from auth and wrapping secrets. |
| `HEIMDALL_PREPARED_TOKEN_TTL_MS`      | Prepared-route token lifetime in milliseconds.                                                    | `300000` (five minutes).                                                                                             |

## Catalog maintenance and retention

| Variable                           | Meaning and format                                         | Requirement/default                                                                |
| ---------------------------------- | ---------------------------------------------------------- | ---------------------------------------------------------------------------------- |
| `HEIMDALL_CATALOG_LEASE_MS`        | Catalog maintenance lease lifetime in milliseconds.        | `60000`.                                                                           |
| `HEIMDALL_CATALOG_LEASE_SCOPE`     | Name of the shared catalog refresh lease.                  | `catalog-refresh`; instances coordinating the same work should use the same scope. |
| `HEIMDALL_INSTANCE_ID`             | Unique owner identifier for the process acquiring a lease. | Omit to use `host:port`. Set distinct nonempty IDs for multiple instances.         |
| `HEIMDALL_RETENTION_USAGE_DAYS`    | Declared usage retention period.                           | `90`; local Compose explicitly overrides to `90`.                                  |
| `HEIMDALL_RETENTION_FEEDBACK_DAYS` | Declared feedback retention period.                        | `180`; local Compose explicitly overrides to `180`.                                |
| `HEIMDALL_RETENTION_METRICS_DAYS`  | Declared metrics retention period.                         | `30`; local Compose explicitly overrides to `30`.                                  |

Retention values declare the intended periods. They do not automatically schedule deletion. Enforcement remains a runbook/operator step in [infra/README.md](../../infra/README.md).

## Frontend, SDK and DSH client variables

| Variable                        | Meaning and where it belongs                                                                                                       | Local example                                                    |
| ------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------- |
| `HEIMDALL_CONSOLE_API_URL`      | Next.js server's gateway address, including its auth proxy target. Server-only.                                                    | `http://127.0.0.1:8080`                                          |
| `HEIMDALL_WEB_BUILD_DIR`        | Optional Next.js output directory for isolated builds. Set consistently at build and start; it does not change the gateway target. | `.next` by default; `.next-review` for local visual QA.          |
| `NEXT_PUBLIC_HEIMDALL_BASE_URL` | Browser-visible gateway URL used for direct playground streaming and the frontend CSP. Never put a key here.                       | `http://127.0.0.1:8080`                                          |
| `HEIMDALL_BASE_URL`             | Client application/DSH gateway address, passed to the SDK.                                                                         | `http://127.0.0.1:8080`                                          |
| `HEIMDALL_API_KEY`              | Client's Heimdall-issued application API key; not an OpenRouter or Jev key. Pass it to the SDK privately.                          | A key created in Heimdall or emitted by local example bootstrap. |
| `HEIMDALL_WORKSPACE`            | DSH profile's coding workspace directory.                                                                                          | Absolute Windows path to the repository the agent should edit.   |
| `HEIMDALL_SESSIONS`             | DSH session storage root.                                                                                                          | Absolute Windows path to a local session directory.              |
| `HEIMDALL_DSH_HOME`             | DSH runtime configuration/storage directory.                                                                                       | Absolute Windows path chosen by the caller.                      |
| `HEIMDALL_AGENTS_HOME`          | DSH agent metadata/configuration directory.                                                                                        | Absolute Windows path chosen by the caller.                      |

Only `NEXT_PUBLIC_` variables are intended for browser exposure. Provider keys, auth secrets, connection material and application API keys must remain private. The frontend URL setting permits a CSP origin; it does not configure gateway CORS or prove that cross-origin streaming works.

## Test and pilot settings

| Variable                       | Meaning                                                            | Current status                                                                                                                                                             |
| ------------------------------ | ------------------------------------------------------------------ | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `TEST_DATABASE_URL`            | PostgreSQL URL for automated database tests.                       | Tests can create/drop isolated test databases and truncate data. Use a disposable test cluster, not the database you are exploring in the UI. Not needed to start the app. |
| `HEIMDALL_T047_HOSTED_MODELS`  | Intended hosted-model shortlist for the T047 portability exercise. | Declared in `.env.example`; no current runtime reader found. Not model-catalog configuration.                                                                              |
| `HEIMDALL_LOCAL_MODEL`         | Intended local-model ID for a pilot.                               | Declared planning input; no current runtime reader found. Must also exist in a proper model profile when used.                                                             |
| `HEIMDALL_PILOT_SPEND_CAP_USD` | Intended live-test spending ceiling.                               | Declared planning input; **not an automatically enforced gateway spend cap**. Founder-approved total test budget is USD 2.                                                 |
| `HEIMDALL_PILOT_TENANT`        | Intended pilot tenant label.                                       | Declared planning input; does not create a tenant.                                                                                                                         |
| `HEIMDALL_PILOT_PROVIDERS`     | Intended pilot-provider shortlist.                                 | Declared planning input; does not configure policy permissions.                                                                                                            |

DSH's `STUB_*` variables belong to the connector's test server, not application configuration. They are not needed for the local console setup.

## Applying changes

- For changed gateway environment values, recreate its container: `docker compose --env-file .env up -d --force-recreate gateway`. `docker compose restart` does not load changed container environment values.
- For gateway code/Dockerfile changes, rebuild: `docker compose --env-file .env up -d --build gateway`.
- For changed frontend variables, restart `pnpm --filter @heimdall/web dev`. Production browser variables require a fresh frontend build.
- `docker compose --env-file .env config --quiet` checks Compose syntax without printing resolved secrets. Avoid sharing ordinary `docker compose config` output.
- Do not `source .env` in Bash: Compose/Node dotenv files are not necessarily shell scripts. Use the loading methods above.

## Implementation sources

- [Gateway configuration](../../apps/gateway/src/platform/config.ts)
- [Gateway composition](../../apps/gateway/src/main.ts)
- [Provider wiring](../../apps/gateway/src/modules/invocation/application/providers.ts)
- [Identity service](../../apps/gateway/src/modules/identity/application/service.ts)
- [Connection encryption](../../apps/gateway/src/modules/connections/domain/connections.ts)
- [Compose](../../docker-compose.yml), [frontend configuration](../../apps/web/next.config.mjs), [DSH profile](../../integrations/deepseek-harness/profiles/heimdall-v1.yml)

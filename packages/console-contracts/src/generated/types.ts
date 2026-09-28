/* Generated from src/schemas/console.v1.json — do not edit. */
export const CONSOLE_SCHEMA_ID = 'https://heimdall/schemas/console/v1' as const;
export const CONSOLE_SCHEMA_VERSION = '1' as const;

/**
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "consoleErrorCode".
 */
export type ConsoleErrorCode =
  | 'UNAUTHENTICATED'
  | 'SESSION_EXPIRED'
  | 'FORBIDDEN'
  | 'NOT_FOUND'
  | 'INVALID_REQUEST'
  | 'CONFLICT'
  | 'STALE_REVISION'
  | 'GONE'
  | 'RATE_LIMITED'
  | 'POLICY_WIDENING_DENIED'
  | 'ENDPOINT_REJECTED'
  | 'SECRET_WRITE_ONLY'
  | 'DEMO_MODE_ONLY'
  | 'CATALOG_UNAVAILABLE'
  | 'PROVIDER_UNAVAILABLE'
  | 'INTERNAL';
/**
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "membershipRole".
 */
export type MembershipRole = 'owner' | 'admin' | 'developer' | 'viewer';
/**
 * Machine principals follow their own authenticated scope; they are never treated as an end user and cannot act in the browser session.
 *
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "principalKind".
 */
export type PrincipalKind = 'human' | 'machine' | 'platform-operator' | 'platform-support';
/**
 * RFC3339 date-time string with bounded length. The pattern checks field ranges; impossible calendar dates (e.g. February 30) pass the shape check and remain a consumer concern. Ajv strict mode has no format plugin by design, so a pattern is used instead.
 *
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "timestamp".
 */
export type Timestamp = string;
/**
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "id".
 */
export type Id = string;
/**
 * A label, not an enforced isolation boundary, until a documented per-environment policy binding exists. Do not claim isolation the backend does not enforce.
 *
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "environmentLabel".
 */
export type EnvironmentLabel = 'development' | 'staging' | 'production';
/**
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "applicationProfile".
 */
export type ApplicationProfile = 'coding-agent' | 'chat' | 'rag';
/**
 * Unknown is first-class. A missing measurement never becomes zero or `available`.
 *
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "availability".
 */
export type Availability = 'available' | 'unavailable' | 'unknown';
/**
 * Distinct evidence types are never collapsed into one invented score: a vendor declaration, a price snapshot, a public benchmark and a held-out Heimdall measurement are different.
 *
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "evidenceKind".
 */
export type EvidenceKind = 'declared' | 'price' | 'measured' | 'benchmark' | 'unknown';
/**
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "activityStatus".
 */
export type ActivityStatus =
  | 'completed'
  | 'rejected'
  | 'failed'
  | 'cancelled'
  | 'interrupted'
  | 'uncertain'
  | 'in_progress';
/**
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "limitKind".
 */
export type LimitKind = 'hard-cap' | 'soft-target' | 'rate' | 'concurrency';
/**
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "connectionProvider".
 */
export type ConnectionProvider = 'openrouter' | 'openai' | 'anthropic' | 'openai-compatible';
/**
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "connectionStatus".
 */
export type ConnectionStatus = 'unverified' | 'ready' | 'invalid' | 'revoked';

/**
 * Management/control-plane contracts (FE010). This is the presentation boundary over the gateway modular monolith: browser sessions and scoped keys, never a second business backend. Inference request/result DTOs are separate (@heimdall/contracts) and are not redefined here.
 */
export interface HeimdallConsoleContractsV1 {
  [k: string]: unknown;
}
/**
 * Public no-store authentication availability. Configuration flags only; no provider secrets or OTPs.
 *
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "authMethods".
 */
export interface AuthMethods {
  password: boolean;
  google: boolean;
  emailDelivery: 'console' | 'disabled';
}
/**
 * Uniform console error body. requestId is always present for support correlation; values never include secrets, prompts or provider internals.
 *
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "consoleError".
 */
export interface ConsoleError {
  code: ConsoleErrorCode;
  message: string;
  requestId: string;
  retryable: boolean;
  field?: string;
}
/**
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "consoleErrorEnvelope".
 */
export interface ConsoleErrorEnvelope {
  error: ConsoleError;
}
/**
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "pagination".
 */
export interface Pagination {
  cursor?: string | null;
  nextCursor?: string | null;
  limit: number;
  total?: number;
}
/**
 * Server-derived session identity. The client never supplies tenantId or role as authority; they are read from here.
 *
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "sessionContext".
 */
export interface SessionContext {
  accountId: Id;
  displayName?: string | null;
  email: string;
  emailVerified: boolean;
  principalKind: PrincipalKind;
  /**
   * @maxItems 100
   */
  workspaces: {
    workspaceId: Id;
    name: string;
    role: MembershipRole;
  }[];
  expiresAt: Timestamp;
  csrfToken?: string;
}
/**
 * Heimdall-owned profile. Credentials (password, verification, recovery) belong to the identity provider, not here.
 *
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "profile".
 */
export interface Profile {
  accountId: Id;
  fullName: string;
  email: string;
  company?: string | null;
  role?: string | null;
  intendedUse?: string | null;
  bio?: string | null;
  createdAt: Timestamp;
  updatedAt: Timestamp;
}
/**
 * Only optional profile fields are editable here. Email changes go through the identity provider.
 *
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "profileUpdate".
 */
export interface ProfileUpdate {
  fullName?: string;
  company?: string | null;
  role?: string | null;
  intendedUse?: string | null;
  bio?: string | null;
}
/**
 * A workspace is a tenant. Platform operations are a separate permission domain and are not represented here.
 *
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "workspace".
 */
export interface Workspace {
  workspaceId: Id;
  name: string;
  role: MembershipRole;
  status: 'active' | 'suspended' | 'pending-deletion';
  createdAt: Timestamp;
  memberCount?: number;
  applicationCount?: number;
}
/**
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "workspaceList".
 */
export interface WorkspaceList {
  /**
   * @maxItems 100
   */
  workspaces: Workspace[];
  pagination?: Pagination;
}
/**
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "membership".
 */
export interface Membership {
  membershipId: Id;
  workspaceId: Id;
  accountId: Id;
  displayName?: string | null;
  email: string;
  role: MembershipRole;
  status: 'active' | 'invited' | 'removed';
  joinedAt: Timestamp;
  lastActiveAt?: Timestamp | null;
}
/**
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "memberList".
 */
export interface MemberList {
  /**
   * @maxItems 100
   */
  members: Membership[];
  pagination?: Pagination;
}
/**
 * The invite token is single-use and bounded; it is never returned by list/read operations.
 *
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "invitation".
 */
export interface Invitation {
  invitationId: Id;
  workspaceId: Id;
  email: string;
  role: MembershipRole;
  status: 'sent' | 'accepted' | 'revoked' | 'expired';
  createdAt: Timestamp;
  expiresAt: Timestamp;
  invitedByAccountId?: Id;
}
/**
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "invitationCreate".
 */
export interface InvitationCreate {
  email: string;
  role: MembershipRole;
}
/**
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "application".
 */
export interface Application {
  applicationId: Id;
  workspaceId: Id;
  name: string;
  profile: ApplicationProfile;
  environment: EnvironmentLabel;
  policyVersion?: string | null;
  status: 'active' | 'archived';
  createdAt: Timestamp;
  updatedAt: Timestamp;
  revision: number;
}
/**
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "applicationList".
 */
export interface ApplicationList {
  /**
   * @maxItems 100
   */
  applications: Application[];
  pagination?: Pagination;
}
/**
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "applicationCreate".
 */
export interface ApplicationCreate {
  name: string;
  profile: ApplicationProfile;
  environment: EnvironmentLabel;
}
/**
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "applicationUpdate".
 */
export interface ApplicationUpdate {
  name?: string;
  environment?: EnvironmentLabel;
  policyVersion?: string | null;
  status?: 'active' | 'archived';
  expectedRevision: number;
}
/**
 * List/read never returns the secret or its hash. `prefix` is a safe display fragment; `publicId` is the stable identifier.
 *
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "apiKey".
 */
export interface ApiKey {
  keyId: Id;
  publicId: string;
  prefix: string;
  name: string;
  workspaceId: Id;
  applicationId?: string | null;
  createdAt: Timestamp;
  expiresAt?: Timestamp | null;
  lastUsedAt?: Timestamp | null;
  status: 'active' | 'revoked' | 'expired';
  createdByAccountId?: Id;
}
/**
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "apiKeyList".
 */
export interface ApiKeyList {
  /**
   * @maxItems 100
   */
  keys: ApiKey[];
  pagination?: Pagination;
}
/**
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "apiKeyCreate".
 */
export interface ApiKeyCreate {
  name: string;
  expiresAt?: Timestamp | null;
}
/**
 * One-time issuance response. The response must be served with Cache-Control: no-store and the secret must never be re-readable, logged, or cached.
 *
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "apiKeyIssued".
 */
export interface ApiKeyIssued {
  key: ApiKey;
  secret: string;
  warning?: string;
}
/**
 * The authoritative rule schema is @heimdall/contracts#policyRule and is validated server-side. The console never invents rule semantics; this projection is passed through for display and publishing.
 *
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "policyRule".
 */
export interface PolicyRule {
  [k: string]: unknown;
}
/**
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "policyVersion".
 */
export interface PolicyVersion {
  policyId: Id;
  workspaceId: Id;
  version: string;
  active: boolean;
  rule: PolicyRule;
  createdAt: Timestamp;
  createdByAccountId?: Id;
  parentVersion?: string | null;
}
/**
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "policyVersionList".
 */
export interface PolicyVersionList {
  /**
   * @maxItems 200
   */
  versions: PolicyVersion[];
  activeVersion?: string | null;
  pagination?: Pagination;
}
/**
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "policyPublish".
 */
export interface PolicyPublish {
  version: string;
  rule: PolicyRule;
  expectedActiveVersion?: string | null;
  activate?: boolean;
}
/**
 * Tenant-safe model projection. Private endpoints/configs/evidence of other tenants never appear here.
 *
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "modelView".
 */
export interface ModelView {
  candidateId: Id;
  displayName: string;
  provider?: string | null;
  revision?: string | null;
  availability: Availability;
  /**
   * @maxItems 32
   */
  unavailableReasons?: string[];
  /**
   * Per-modality support: unknown|verified|unsupported.
   */
  modalities?: {
    [k: string]: 'unknown' | 'verified' | 'unsupported';
  };
  contextTokens?: number | null;
  price?: {
    currency: string;
    unit: string;
    inputPerMillion?: string | null;
    outputPerMillion?: string | null;
    effectiveAt?: Timestamp;
    evidence: EvidenceKind;
  } | null;
  evidenceStatus: {
    quality: EvidenceKind;
    latency: EvidenceKind;
    successRate: EvidenceKind;
    observedAt?: Timestamp | null;
    stale?: boolean;
  };
}
/**
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "modelViewList".
 */
export interface ModelViewList {
  /**
   * @maxItems 500
   */
  models: ModelView[];
  revision?: string | null;
  catalogStatus: 'live' | 'stale' | 'unavailable' | 'fixture';
  pagination?: Pagination;
}
/**
 * A tool is described and selected, never executed by Heimdall. Untrusted descriptions are rendered as text.
 *
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "toolDefinition".
 */
export interface ToolDefinition {
  toolId: Id;
  workspaceId: Id;
  applicationId?: string | null;
  version: string;
  description: string;
  inputSchema: {
    [k: string]: unknown;
  };
  sideEffect: 'read' | 'write' | 'external';
  essential?: boolean;
  bundle?: string | null;
  createdAt?: Timestamp;
  revision?: number;
}
/**
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "toolDefinitionWrite".
 */
export interface ToolDefinitionWrite {
  toolId: Id;
  version: string;
  description: string;
  inputSchema: {
    [k: string]: unknown;
  };
  sideEffect: 'read' | 'write' | 'external';
  essential?: boolean;
  bundle?: string | null;
  applicationId?: string | null;
}
/**
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "toolLibraryList".
 */
export interface ToolLibraryList {
  /**
   * @maxItems 500
   */
  tools: ToolDefinition[];
  pagination?: Pagination;
}
/**
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "attemptSummary".
 */
export interface AttemptSummary {
  attemptId: Id;
  candidateId: Id;
  status: ActivityStatus;
  startedAt: Timestamp;
  durationMs?: number | null;
  outputTokens?: number | null;
  inputTokens?: number | null;
  certainty: 'not_started' | 'possibly_started' | 'completed';
}
/**
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "activityItem".
 */
export interface ActivityItem {
  requestId: Id;
  workspaceId: Id;
  applicationId?: string | null;
  keyPublicId?: string | null;
  status: ActivityStatus;
  selectedCandidateId?: string | null;
  actualCandidateId?: string | null;
  fallbackUsed: boolean;
  startedAt: Timestamp;
  durationMs?: number | null;
  /**
   * @maxItems 256
   */
  selectedToolIds?: string[];
  outcome?: string | null;
  contentRetained?: boolean;
}
/**
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "activityList".
 */
export interface ActivityList {
  /**
   * @maxItems 100
   */
  items: ActivityItem[];
  pagination?: Pagination;
}
/**
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "activityDetail".
 */
export interface ActivityDetail {
  item: ActivityItem;
  decisionId?: string | null;
  /**
   * @maxItems 32
   */
  attempts: AttemptSummary[];
  /**
   * @maxItems 32
   */
  reasonCodes?: string[];
  policyVersion?: string | null;
  catalogRevision?: string | null;
  costCertainty: 'estimated' | 'reserved' | 'confirmed' | 'uncertain';
  estimatedCostMinor?: string | null;
  confirmedCostMinor?: string | null;
  currency?: string | null;
}
/**
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "usageLine".
 */
export interface UsageLine {
  dimension: string;
  key?: string | null;
  requests: number;
  inputTokens?: number | null;
  outputTokens?: number | null;
  estimatedMinor?: string | null;
  reservedMinor?: string | null;
  confirmedMinor?: string | null;
  uncertainMinor?: string | null;
  classifierMinor?: string | null;
}
/**
 * Estimate, reservation, confirmed and uncertain spend are separate. Missing cost stays unknown (null), never zero. Mixed-currency summation is refused.
 *
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "usageSummary".
 */
export interface UsageSummary {
  workspaceId: Id;
  from: Timestamp;
  to: Timestamp;
  timezone?: string;
  currency: string;
  /**
   * @maxItems 500
   */
  lines: UsageLine[];
  unknownCostRequests: number;
  mixedCurrencyDetected?: boolean;
}
/**
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "limit".
 */
export interface Limit {
  limitId: Id;
  workspaceId: Id;
  kind: LimitKind;
  scope: 'workspace' | 'application' | 'key';
  scopeId?: string | null;
  currency?: string | null;
  amountMinor?: string | null;
  enforced: boolean;
}
/**
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "limitList".
 */
export interface LimitList {
  /**
   * @maxItems 200
   */
  limits: Limit[];
}
/**
 * Only restrictive changes are accepted by the server. Demo billing and mock top-ups never change these values.
 *
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "limitUpdate".
 */
export interface LimitUpdate {
  limitId: Id;
  amountMinor?: string | null;
  enabled?: boolean;
}
/**
 * Provider/model identity is separate from endpoint configuration. Secrets are write-only: no list/read ever returns a secret value, and it is excluded from logs, cache, export and support.
 *
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "connection".
 */
export interface Connection {
  connectionId: Id;
  workspaceId: Id;
  applicationId?: string | null;
  provider: ConnectionProvider;
  label: string;
  baseUrl?: string | null;
  /**
   * @maxItems 200
   */
  models: string[];
  status: ConnectionStatus;
  fundingMode: 'byok' | 'platform';
  secretVersion: number;
  createdAt: Timestamp;
  lastTestedAt?: Timestamp | null;
  lastTestResult?: string | null;
}
/**
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "connectionList".
 */
export interface ConnectionList {
  /**
   * @maxItems 100
   */
  connections: Connection[];
}
/**
 * The secret is accepted once and never returned. Hosted endpoints cannot target loopback/private/link-local/metadata addresses; custom endpoints are SSRF-validated. Platform-funded mode is separate and default-off.
 *
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "connectionCreate".
 */
export interface ConnectionCreate {
  provider: ConnectionProvider;
  label: string;
  baseUrl?: string | null;
  /**
   * @maxItems 200
   */
  models: string[];
  secret: string;
  fundingMode: 'byok' | 'platform';
  applicationId?: string | null;
  allowPrivateNetwork?: boolean;
}
/**
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "connectionRotate".
 */
export interface ConnectionRotate {
  secret: string;
  expectedSecretVersion: number;
}
/**
 * A test may incur a provider charge; it obeys the same limits as a normal call and never forwards the credential to an unvalidated redirected host.
 *
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "connectionTest".
 */
export interface ConnectionTest {
  ok: boolean;
  latencyMs?: number | null;
  checkedAt: Timestamp;
  detail?: string;
  possibleCost: boolean;
}
/**
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "demoPlan".
 */
export interface DemoPlan {
  planId: Id;
  name: string;
  description?: string;
  demoOnly: boolean;
}
/**
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "demoPlanList".
 */
export interface DemoPlanList {
  /**
   * @maxItems 20
   */
  plans:
    | []
    | [DemoPlan]
    | [DemoPlan, DemoPlan]
    | [DemoPlan, DemoPlan, DemoPlan]
    | [DemoPlan, DemoPlan, DemoPlan, DemoPlan]
    | [DemoPlan, DemoPlan, DemoPlan, DemoPlan, DemoPlan]
    | [DemoPlan, DemoPlan, DemoPlan, DemoPlan, DemoPlan, DemoPlan]
    | [DemoPlan, DemoPlan, DemoPlan, DemoPlan, DemoPlan, DemoPlan, DemoPlan]
    | [DemoPlan, DemoPlan, DemoPlan, DemoPlan, DemoPlan, DemoPlan, DemoPlan, DemoPlan]
    | [DemoPlan, DemoPlan, DemoPlan, DemoPlan, DemoPlan, DemoPlan, DemoPlan, DemoPlan, DemoPlan]
    | [
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
      ]
    | [
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
      ]
    | [
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
      ]
    | [
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
      ]
    | [
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
      ]
    | [
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
      ]
    | [
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
      ]
    | [
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
      ]
    | [
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
      ]
    | [
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
      ]
    | [
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
        DemoPlan,
      ];
  notice: string;
}
/**
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "demoPayment".
 */
export interface DemoPayment {
  paymentId: Id;
  kind: 'top-up' | 'subscription' | 'refund';
  amountMinor: string;
  currency: string;
  status: 'succeeded' | 'declined' | 'pending' | 'cancelled';
  createdAt: Timestamp;
  demoOnly: boolean;
  idempotencyKey?: string | null;
}
/**
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "demoPaymentList".
 */
export interface DemoPaymentList {
  /**
   * @maxItems 200
   */
  payments: DemoPayment[];
  demoBalanceMinor: string;
  currency: string;
  notice: string;
  pagination?: Pagination;
}
/**
 * No card/bank details are ever collected. The outcome is simulated deterministically.
 *
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "demoCheckoutRequest".
 */
export interface DemoCheckoutRequest {
  planId?: string | null;
  topUpMinor?: string | null;
  currency: string;
  scenario: 'success' | 'declined' | 'pending' | 'cancelled';
  idempotencyKey: string;
}
/**
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "demoCheckoutResult".
 */
export interface DemoCheckoutResult {
  payment: DemoPayment;
  demoBalanceMinor: string;
  notice: string;
  credited: boolean;
}
/**
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "auditEvent".
 */
export interface AuditEvent {
  auditId: Id;
  workspaceId: Id;
  actorAccountId?: string | null;
  actorKeyPublicId?: string | null;
  action: string;
  resourceType: string;
  resourceId?: string | null;
  at: Timestamp;
  summary: string;
}
/**
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "auditList".
 */
export interface AuditList {
  /**
   * @maxItems 200
   */
  events: AuditEvent[];
  pagination?: Pagination;
}
/**
 * Safe client projection only: the effective decision for this trusted context. Clients cannot select a user/region to bypass a rule.
 *
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "featureFlag".
 */
export interface FeatureFlag {
  flagId: Id;
  enabled: boolean;
  source: 'default' | 'platform' | 'region' | 'tenant' | 'user';
  reason?: string;
  revision?: string;
}
/**
 * This interface was referenced by `HeimdallConsoleContractsV1`'s JSON-Schema
 * via the `definition` "featureFlagProjection".
 */
export interface FeatureFlagProjection {
  /**
   * @maxItems 500
   */
  flags: FeatureFlag[];
  revision?: string;
}

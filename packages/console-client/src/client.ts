// Typed console client (FE012). One method per `/console/v1` operation declared
// in @heimdall/console-contracts. It is a thin, browser-safe adapter: no
// business rules, no persistence, no secrets in storage.
import type {
  ActivityDetail,
  ActivityList,
  ApiKey,
  ApiKeyCreate,
  ApiKeyIssued,
  ApiKeyList,
  Application,
  ApplicationCreate,
  ApplicationList,
  ApplicationUpdate,
  AuditList,
  Connection,
  ConnectionCreate,
  ConnectionList,
  ConnectionRotate,
  ConnectionTest,
  DemoCheckoutRequest,
  DemoCheckoutResult,
  DemoPaymentList,
  DemoPlanList,
  FeatureFlagProjection,
  Invitation,
  InvitationCreate,
  LimitList,
  LimitUpdate,
  MemberList,
  Membership,
  ModelViewList,
  PolicyPublish,
  PolicyVersion,
  PolicyVersionList,
  Profile,
  ProfileUpdate,
  SessionContext,
  ToolDefinition,
  ToolDefinitionWrite,
  ToolLibraryList,
  UsageSummary,
  Workspace,
  WorkspaceList,
} from '@heimdall/console-contracts';
import type { ConsoleResult } from './errors.js';
import { ConsoleTransport, type TransportOptions } from './transport.js';

export interface ConsoleClientOptions extends TransportOptions {
  /** Optional feature-flag projection loader; when absent the client omits it. */
  readonly flags?: () => Promise<ConsoleResult<FeatureFlagProjection>>;
}

export class ConsoleClient {
  readonly transport: ConsoleTransport;

  constructor(options: ConsoleClientOptions = {}) {
    this.transport = new ConsoleTransport(options);
  }

  // --- Identity / session -------------------------------------------------
  getSession(signal?: AbortSignal): Promise<ConsoleResult<SessionContext>> {
    return this.transport.send({
      method: 'GET',
      path: '/console/v1/session',
      ...(signal ? { signal } : {}),
    });
  }
  getProfile(signal?: AbortSignal): Promise<ConsoleResult<Profile>> {
    return this.transport.send({
      method: 'GET',
      path: '/console/v1/profile',
      ...(signal ? { signal } : {}),
    });
  }
  updateProfile(body: ProfileUpdate, signal?: AbortSignal): Promise<ConsoleResult<Profile>> {
    return this.transport.send({
      method: 'PATCH',
      path: '/console/v1/profile',
      body,
      ...(signal ? { signal } : {}),
    });
  }

  // --- Workspaces / membership -------------------------------------------
  listWorkspaces(query?: {
    cursor?: string;
    limit?: number;
  }): Promise<ConsoleResult<WorkspaceList>> {
    return this.transport.send({
      method: 'GET',
      path: '/console/v1/workspaces',
      ...(query ? { query } : {}),
    });
  }
  getWorkspace(workspaceId: string): Promise<ConsoleResult<Workspace>> {
    return this.transport.send({
      method: 'GET',
      path: `/console/v1/workspaces/${encodeURIComponent(workspaceId)}`,
    });
  }
  listMembers(
    workspaceId: string,
    query?: { cursor?: string; limit?: number },
  ): Promise<ConsoleResult<MemberList>> {
    return this.transport.send({
      method: 'GET',
      path: `/console/v1/workspaces/${encodeURIComponent(workspaceId)}/members`,
      ...(query ? { query } : {}),
    });
  }
  createInvitation(
    workspaceId: string,
    body: InvitationCreate,
    idempotencyKey?: string,
  ): Promise<ConsoleResult<Invitation>> {
    return this.transport.send({
      method: 'POST',
      path: `/console/v1/workspaces/${encodeURIComponent(workspaceId)}/invitations`,
      body,
      ...(idempotencyKey ? { idempotencyKey } : {}),
    });
  }
  acceptInvitation(token: string): Promise<ConsoleResult<Membership>> {
    return this.transport.send({
      method: 'POST',
      path: `/console/v1/invitations/${encodeURIComponent(token)}/accept`,
    });
  }

  // --- Applications -------------------------------------------------------
  listApplications(
    workspaceId: string,
    query?: { cursor?: string; limit?: number },
  ): Promise<ConsoleResult<ApplicationList>> {
    return this.transport.send({
      method: 'GET',
      path: `/console/v1/workspaces/${encodeURIComponent(workspaceId)}/applications`,
      ...(query ? { query } : {}),
    });
  }
  createApplication(
    workspaceId: string,
    body: ApplicationCreate,
    idempotencyKey?: string,
  ): Promise<ConsoleResult<Application>> {
    return this.transport.send({
      method: 'POST',
      path: `/console/v1/workspaces/${encodeURIComponent(workspaceId)}/applications`,
      body,
      ...(idempotencyKey ? { idempotencyKey } : {}),
    });
  }
  getApplication(workspaceId: string, applicationId: string): Promise<ConsoleResult<Application>> {
    return this.transport.send({
      method: 'GET',
      path: `/console/v1/workspaces/${encodeURIComponent(workspaceId)}/applications/${encodeURIComponent(applicationId)}`,
    });
  }
  updateApplication(
    workspaceId: string,
    applicationId: string,
    body: ApplicationUpdate,
  ): Promise<ConsoleResult<Application>> {
    return this.transport.send({
      method: 'PATCH',
      path: `/console/v1/workspaces/${encodeURIComponent(workspaceId)}/applications/${encodeURIComponent(applicationId)}`,
      body,
    });
  }

  // --- Keys ---------------------------------------------------------------
  listKeys(workspaceId: string, applicationId: string): Promise<ConsoleResult<ApiKeyList>> {
    return this.transport.send({
      method: 'GET',
      path: `/console/v1/workspaces/${encodeURIComponent(workspaceId)}/applications/${encodeURIComponent(applicationId)}/keys`,
    });
  }
  createKey(
    workspaceId: string,
    applicationId: string,
    body: ApiKeyCreate,
  ): Promise<ConsoleResult<ApiKeyIssued>> {
    return this.transport.send({
      method: 'POST',
      path: `/console/v1/workspaces/${encodeURIComponent(workspaceId)}/applications/${encodeURIComponent(applicationId)}/keys`,
      body,
      // Creation is idempotent on the server; never auto-retried by the client.
      ...(body.name ? { idempotencyKey: `key:${workspaceId}:${applicationId}:${body.name}` } : {}),
    });
  }
  revokeKey(
    workspaceId: string,
    applicationId: string,
    keyId: string,
  ): Promise<ConsoleResult<ApiKey>> {
    return this.transport.send({
      method: 'POST',
      path: `/console/v1/workspaces/${encodeURIComponent(workspaceId)}/applications/${encodeURIComponent(applicationId)}/keys/${encodeURIComponent(keyId)}/revoke`,
    });
  }

  // --- Policies -----------------------------------------------------------
  listPolicies(
    workspaceId: string,
    query?: { cursor?: string; limit?: number },
  ): Promise<ConsoleResult<PolicyVersionList>> {
    return this.transport.send({
      method: 'GET',
      path: `/console/v1/workspaces/${encodeURIComponent(workspaceId)}/policies`,
      ...(query ? { query } : {}),
    });
  }
  getPolicy(workspaceId: string, version: string): Promise<ConsoleResult<PolicyVersion>> {
    return this.transport.send({
      method: 'GET',
      path: `/console/v1/workspaces/${encodeURIComponent(workspaceId)}/policies/${encodeURIComponent(version)}`,
    });
  }
  publishPolicy(workspaceId: string, body: PolicyPublish): Promise<ConsoleResult<PolicyVersion>> {
    return this.transport.send({
      method: 'POST',
      path: `/console/v1/workspaces/${encodeURIComponent(workspaceId)}/policies/publish`,
      body,
    });
  }

  // --- Model views / tools ------------------------------------------------
  listModels(
    workspaceId: string,
    query?: { cursor?: string; limit?: number },
  ): Promise<ConsoleResult<ModelViewList>> {
    return this.transport.send({
      method: 'GET',
      path: `/console/v1/workspaces/${encodeURIComponent(workspaceId)}/models`,
      ...(query ? { query } : {}),
    });
  }
  listTools(
    workspaceId: string,
    query?: { cursor?: string; limit?: number },
  ): Promise<ConsoleResult<ToolLibraryList>> {
    return this.transport.send({
      method: 'GET',
      path: `/console/v1/workspaces/${encodeURIComponent(workspaceId)}/tools`,
      ...(query ? { query } : {}),
    });
  }
  createTool(
    workspaceId: string,
    body: ToolDefinitionWrite,
  ): Promise<ConsoleResult<ToolDefinition>> {
    return this.transport.send({
      method: 'POST',
      path: `/console/v1/workspaces/${encodeURIComponent(workspaceId)}/tools`,
      body,
    });
  }

  // --- Activity / usage / limits -----------------------------------------
  listActivity(
    workspaceId: string,
    query?: { cursor?: string; limit?: number; status?: string; applicationId?: string },
  ): Promise<ConsoleResult<ActivityList>> {
    return this.transport.send({
      method: 'GET',
      path: `/console/v1/workspaces/${encodeURIComponent(workspaceId)}/activity`,
      ...(query ? { query } : {}),
    });
  }
  getActivityDetail(
    workspaceId: string,
    requestId: string,
  ): Promise<ConsoleResult<ActivityDetail>> {
    return this.transport.send({
      method: 'GET',
      path: `/console/v1/workspaces/${encodeURIComponent(workspaceId)}/activity/${encodeURIComponent(requestId)}`,
    });
  }
  getUsage(
    workspaceId: string,
    query?: { from?: string; to?: string; timezone?: string; dimension?: string },
  ): Promise<ConsoleResult<UsageSummary>> {
    return this.transport.send({
      method: 'GET',
      path: `/console/v1/workspaces/${encodeURIComponent(workspaceId)}/usage`,
      ...(query ? { query } : {}),
    });
  }
  getLimits(workspaceId: string): Promise<ConsoleResult<LimitList>> {
    return this.transport.send({
      method: 'GET',
      path: `/console/v1/workspaces/${encodeURIComponent(workspaceId)}/limits`,
    });
  }
  updateLimits(workspaceId: string, body: LimitUpdate): Promise<ConsoleResult<LimitList>> {
    return this.transport.send({
      method: 'PATCH',
      path: `/console/v1/workspaces/${encodeURIComponent(workspaceId)}/limits`,
      body,
    });
  }

  // --- Connections --------------------------------------------------------
  listConnections(workspaceId: string): Promise<ConsoleResult<ConnectionList>> {
    return this.transport.send({
      method: 'GET',
      path: `/console/v1/workspaces/${encodeURIComponent(workspaceId)}/connections`,
    });
  }
  createConnection(
    workspaceId: string,
    body: ConnectionCreate,
  ): Promise<ConsoleResult<Connection>> {
    return this.transport.send({
      method: 'POST',
      path: `/console/v1/workspaces/${encodeURIComponent(workspaceId)}/connections`,
      body,
    });
  }
  testConnection(
    workspaceId: string,
    connectionId: string,
  ): Promise<ConsoleResult<ConnectionTest>> {
    return this.transport.send({
      method: 'POST',
      path: `/console/v1/workspaces/${encodeURIComponent(workspaceId)}/connections/${encodeURIComponent(connectionId)}/test`,
    });
  }
  rotateConnection(
    workspaceId: string,
    connectionId: string,
    body: ConnectionRotate,
  ): Promise<ConsoleResult<Connection>> {
    return this.transport.send({
      method: 'POST',
      path: `/console/v1/workspaces/${encodeURIComponent(workspaceId)}/connections/${encodeURIComponent(connectionId)}/rotate`,
      body,
    });
  }
  revokeConnection(workspaceId: string, connectionId: string): Promise<ConsoleResult<Connection>> {
    return this.transport.send({
      method: 'POST',
      path: `/console/v1/workspaces/${encodeURIComponent(workspaceId)}/connections/${encodeURIComponent(connectionId)}/revoke`,
    });
  }

  // --- Mock billing (sandbox; never moves real money) ---------------------
  listDemoPlans(workspaceId: string): Promise<ConsoleResult<DemoPlanList>> {
    return this.transport.send({
      method: 'GET',
      path: `/console/v1/workspaces/${encodeURIComponent(workspaceId)}/billing/plans`,
    });
  }
  demoCheckout(
    workspaceId: string,
    body: DemoCheckoutRequest,
  ): Promise<ConsoleResult<DemoCheckoutResult>> {
    return this.transport.send({
      method: 'POST',
      path: `/console/v1/workspaces/${encodeURIComponent(workspaceId)}/billing/checkout`,
      body,
      idempotencyKey: body.idempotencyKey,
    });
  }
  listDemoPayments(workspaceId: string): Promise<ConsoleResult<DemoPaymentList>> {
    return this.transport.send({
      method: 'GET',
      path: `/console/v1/workspaces/${encodeURIComponent(workspaceId)}/billing/history`,
    });
  }

  // --- Audit / flags ------------------------------------------------------
  listAudit(
    workspaceId: string,
    query?: { cursor?: string; limit?: number },
  ): Promise<ConsoleResult<AuditList>> {
    return this.transport.send({
      method: 'GET',
      path: `/console/v1/workspaces/${encodeURIComponent(workspaceId)}/audit`,
      ...(query ? { query } : {}),
    });
  }
  listFeatureFlags(workspaceId: string): Promise<ConsoleResult<FeatureFlagProjection>> {
    return this.transport.send({
      method: 'GET',
      path: `/console/v1/workspaces/${encodeURIComponent(workspaceId)}/feature-flags`,
    });
  }
}

export function createConsoleClient(options: ConsoleClientOptions = {}): ConsoleClient {
  return new ConsoleClient(options);
}

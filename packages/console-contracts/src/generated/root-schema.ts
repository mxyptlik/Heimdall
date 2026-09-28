/* Generated from src/schemas/console.v1.json — do not edit. */
import type { SchemaObject } from 'ajv/dist/2020.js';
export const CONSOLE_SCHEMA_ID = 'https://heimdall/schemas/console/v1' as const;
export const ROOT_SCHEMA: SchemaObject = {
  title: 'Heimdall console contracts v1',
  description:
    'Management/control-plane contracts (FE010). This is the presentation boundary over the gateway modular monolith: browser sessions and scoped keys, never a second business backend. Inference request/result DTOs are separate (@heimdall/contracts) and are not redefined here.',
  $defs: {
    authMethods: {
      title: 'AuthMethods',
      description:
        'Public no-store authentication availability. Configuration flags only; no provider secrets or OTPs.',
      type: 'object',
      properties: {
        password: {
          type: 'boolean',
        },
        google: {
          type: 'boolean',
        },
        emailDelivery: {
          type: 'string',
          enum: ['console', 'disabled'],
        },
      },
      required: ['password', 'google', 'emailDelivery'],
      additionalProperties: false,
    },
    consoleErrorCode: {
      title: 'ConsoleErrorCode',
      type: 'string',
      enum: [
        'UNAUTHENTICATED',
        'SESSION_EXPIRED',
        'FORBIDDEN',
        'NOT_FOUND',
        'INVALID_REQUEST',
        'CONFLICT',
        'STALE_REVISION',
        'GONE',
        'RATE_LIMITED',
        'POLICY_WIDENING_DENIED',
        'ENDPOINT_REJECTED',
        'SECRET_WRITE_ONLY',
        'DEMO_MODE_ONLY',
        'CATALOG_UNAVAILABLE',
        'PROVIDER_UNAVAILABLE',
        'INTERNAL',
      ],
    },
    consoleError: {
      title: 'ConsoleError',
      description:
        'Uniform console error body. requestId is always present for support correlation; values never include secrets, prompts or provider internals.',
      type: 'object',
      properties: {
        code: {
          $ref: '#/$defs/consoleErrorCode',
        },
        message: {
          type: 'string',
          minLength: 1,
          maxLength: 2000,
        },
        requestId: {
          type: 'string',
          minLength: 1,
          maxLength: 128,
        },
        retryable: {
          type: 'boolean',
        },
        field: {
          type: 'string',
          maxLength: 256,
        },
      },
      required: ['code', 'message', 'requestId', 'retryable'],
      additionalProperties: false,
    },
    consoleErrorEnvelope: {
      type: 'object',
      properties: {
        error: {
          $ref: '#/$defs/consoleError',
        },
      },
      required: ['error'],
      additionalProperties: false,
    },
    pagination: {
      title: 'Pagination',
      type: 'object',
      properties: {
        cursor: {
          type: ['string', 'null'],
          maxLength: 512,
        },
        nextCursor: {
          type: ['string', 'null'],
          maxLength: 512,
        },
        limit: {
          type: 'integer',
          minimum: 1,
          maximum: 100,
        },
        total: {
          type: 'integer',
          minimum: 0,
        },
      },
      required: ['limit'],
      additionalProperties: false,
    },
    membershipRole: {
      title: 'MembershipRole',
      type: 'string',
      enum: ['owner', 'admin', 'developer', 'viewer'],
    },
    principalKind: {
      title: 'PrincipalKind',
      description:
        'Machine principals follow their own authenticated scope; they are never treated as an end user and cannot act in the browser session.',
      type: 'string',
      enum: ['human', 'machine', 'platform-operator', 'platform-support'],
    },
    timestamp: {
      title: 'Timestamp',
      description:
        'RFC3339 date-time string with bounded length. The pattern checks field ranges; impossible calendar dates (e.g. February 30) pass the shape check and remain a consumer concern. Ajv strict mode has no format plugin by design, so a pattern is used instead.',
      type: 'string',
      pattern:
        '^\\d{4}-(0[1-9]|1[0-2])-(0[1-9]|[12]\\d|3[01])T([01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(\\.\\d{1,9})?(Z|[+-]([01]\\d|2[0-3]):[0-5]\\d)$',
      maxLength: 64,
    },
    id: {
      type: 'string',
      minLength: 1,
      maxLength: 128,
    },
    sessionContext: {
      title: 'SessionContext',
      description:
        'Server-derived session identity. The client never supplies tenantId or role as authority; they are read from here.',
      type: 'object',
      properties: {
        accountId: {
          $ref: '#/$defs/id',
        },
        displayName: {
          type: ['string', 'null'],
          maxLength: 200,
        },
        email: {
          type: 'string',
          minLength: 3,
          maxLength: 320,
        },
        emailVerified: {
          type: 'boolean',
        },
        principalKind: {
          $ref: '#/$defs/principalKind',
        },
        workspaces: {
          type: 'array',
          maxItems: 100,
          items: {
            type: 'object',
            properties: {
              workspaceId: {
                $ref: '#/$defs/id',
              },
              name: {
                type: 'string',
                minLength: 1,
                maxLength: 200,
              },
              role: {
                $ref: '#/$defs/membershipRole',
              },
            },
            required: ['workspaceId', 'name', 'role'],
            additionalProperties: false,
          },
        },
        expiresAt: {
          $ref: '#/$defs/timestamp',
        },
        csrfToken: {
          type: 'string',
          minLength: 16,
          maxLength: 256,
        },
      },
      required: ['accountId', 'email', 'emailVerified', 'principalKind', 'workspaces', 'expiresAt'],
      additionalProperties: false,
    },
    profile: {
      title: 'Profile',
      description:
        'Heimdall-owned profile. Credentials (password, verification, recovery) belong to the identity provider, not here.',
      type: 'object',
      properties: {
        accountId: {
          $ref: '#/$defs/id',
        },
        fullName: {
          type: 'string',
          minLength: 1,
          maxLength: 200,
        },
        email: {
          type: 'string',
          minLength: 3,
          maxLength: 320,
        },
        company: {
          type: ['string', 'null'],
          maxLength: 200,
        },
        role: {
          type: ['string', 'null'],
          maxLength: 120,
        },
        intendedUse: {
          type: ['string', 'null'],
          maxLength: 2000,
        },
        bio: {
          type: ['string', 'null'],
          maxLength: 2000,
        },
        createdAt: {
          $ref: '#/$defs/timestamp',
        },
        updatedAt: {
          $ref: '#/$defs/timestamp',
        },
      },
      required: ['accountId', 'fullName', 'email', 'createdAt', 'updatedAt'],
      additionalProperties: false,
    },
    profileUpdate: {
      title: 'ProfileUpdate',
      description:
        'Only optional profile fields are editable here. Email changes go through the identity provider.',
      type: 'object',
      properties: {
        fullName: {
          type: 'string',
          minLength: 1,
          maxLength: 200,
        },
        company: {
          type: ['string', 'null'],
          maxLength: 200,
        },
        role: {
          type: ['string', 'null'],
          maxLength: 120,
        },
        intendedUse: {
          type: ['string', 'null'],
          maxLength: 2000,
        },
        bio: {
          type: ['string', 'null'],
          maxLength: 2000,
        },
      },
      additionalProperties: false,
    },
    workspace: {
      title: 'Workspace',
      description:
        'A workspace is a tenant. Platform operations are a separate permission domain and are not represented here.',
      type: 'object',
      properties: {
        workspaceId: {
          $ref: '#/$defs/id',
        },
        name: {
          type: 'string',
          minLength: 1,
          maxLength: 200,
        },
        role: {
          $ref: '#/$defs/membershipRole',
        },
        status: {
          type: 'string',
          enum: ['active', 'suspended', 'pending-deletion'],
        },
        createdAt: {
          $ref: '#/$defs/timestamp',
        },
        memberCount: {
          type: 'integer',
          minimum: 0,
        },
        applicationCount: {
          type: 'integer',
          minimum: 0,
        },
      },
      required: ['workspaceId', 'name', 'role', 'status', 'createdAt'],
      additionalProperties: false,
    },
    workspaceList: {
      type: 'object',
      properties: {
        workspaces: {
          type: 'array',
          maxItems: 100,
          items: {
            $ref: '#/$defs/workspace',
          },
        },
        pagination: {
          $ref: '#/$defs/pagination',
        },
      },
      required: ['workspaces'],
      additionalProperties: false,
    },
    membership: {
      title: 'Membership',
      type: 'object',
      properties: {
        membershipId: {
          $ref: '#/$defs/id',
        },
        workspaceId: {
          $ref: '#/$defs/id',
        },
        accountId: {
          $ref: '#/$defs/id',
        },
        displayName: {
          type: ['string', 'null'],
          maxLength: 200,
        },
        email: {
          type: 'string',
          minLength: 3,
          maxLength: 320,
        },
        role: {
          $ref: '#/$defs/membershipRole',
        },
        status: {
          type: 'string',
          enum: ['active', 'invited', 'removed'],
        },
        joinedAt: {
          $ref: '#/$defs/timestamp',
        },
        lastActiveAt: {
          anyOf: [
            {
              $ref: '#/$defs/timestamp',
            },
            {
              type: 'null',
            },
          ],
        },
      },
      required: ['membershipId', 'workspaceId', 'accountId', 'email', 'role', 'status', 'joinedAt'],
      additionalProperties: false,
    },
    memberList: {
      type: 'object',
      properties: {
        members: {
          type: 'array',
          maxItems: 100,
          items: {
            $ref: '#/$defs/membership',
          },
        },
        pagination: {
          $ref: '#/$defs/pagination',
        },
      },
      required: ['members'],
      additionalProperties: false,
    },
    invitation: {
      title: 'Invitation',
      description:
        'The invite token is single-use and bounded; it is never returned by list/read operations.',
      type: 'object',
      properties: {
        invitationId: {
          $ref: '#/$defs/id',
        },
        workspaceId: {
          $ref: '#/$defs/id',
        },
        email: {
          type: 'string',
          minLength: 3,
          maxLength: 320,
        },
        role: {
          $ref: '#/$defs/membershipRole',
        },
        status: {
          type: 'string',
          enum: ['sent', 'accepted', 'revoked', 'expired'],
        },
        createdAt: {
          $ref: '#/$defs/timestamp',
        },
        expiresAt: {
          $ref: '#/$defs/timestamp',
        },
        invitedByAccountId: {
          $ref: '#/$defs/id',
        },
      },
      required: [
        'invitationId',
        'workspaceId',
        'email',
        'role',
        'status',
        'createdAt',
        'expiresAt',
      ],
      additionalProperties: false,
    },
    invitationCreate: {
      type: 'object',
      properties: {
        email: {
          type: 'string',
          minLength: 3,
          maxLength: 320,
        },
        role: {
          $ref: '#/$defs/membershipRole',
        },
      },
      required: ['email', 'role'],
      additionalProperties: false,
    },
    environmentLabel: {
      title: 'EnvironmentLabel',
      description:
        'A label, not an enforced isolation boundary, until a documented per-environment policy binding exists. Do not claim isolation the backend does not enforce.',
      type: 'string',
      enum: ['development', 'staging', 'production'],
    },
    applicationProfile: {
      title: 'ApplicationProfile',
      type: 'string',
      enum: ['coding-agent', 'chat', 'rag'],
    },
    application: {
      title: 'Application',
      type: 'object',
      properties: {
        applicationId: {
          $ref: '#/$defs/id',
        },
        workspaceId: {
          $ref: '#/$defs/id',
        },
        name: {
          type: 'string',
          minLength: 1,
          maxLength: 200,
        },
        profile: {
          $ref: '#/$defs/applicationProfile',
        },
        environment: {
          $ref: '#/$defs/environmentLabel',
        },
        policyVersion: {
          type: ['string', 'null'],
          maxLength: 128,
        },
        status: {
          type: 'string',
          enum: ['active', 'archived'],
        },
        createdAt: {
          $ref: '#/$defs/timestamp',
        },
        updatedAt: {
          $ref: '#/$defs/timestamp',
        },
        revision: {
          type: 'integer',
          minimum: 1,
        },
      },
      required: [
        'applicationId',
        'workspaceId',
        'name',
        'profile',
        'environment',
        'status',
        'createdAt',
        'updatedAt',
        'revision',
      ],
      additionalProperties: false,
    },
    applicationList: {
      type: 'object',
      properties: {
        applications: {
          type: 'array',
          maxItems: 100,
          items: {
            $ref: '#/$defs/application',
          },
        },
        pagination: {
          $ref: '#/$defs/pagination',
        },
      },
      required: ['applications'],
      additionalProperties: false,
    },
    applicationCreate: {
      type: 'object',
      properties: {
        name: {
          type: 'string',
          minLength: 1,
          maxLength: 200,
        },
        profile: {
          $ref: '#/$defs/applicationProfile',
        },
        environment: {
          $ref: '#/$defs/environmentLabel',
        },
      },
      required: ['name', 'profile', 'environment'],
      additionalProperties: false,
    },
    applicationUpdate: {
      type: 'object',
      properties: {
        name: {
          type: 'string',
          minLength: 1,
          maxLength: 200,
        },
        environment: {
          $ref: '#/$defs/environmentLabel',
        },
        policyVersion: {
          type: ['string', 'null'],
          maxLength: 128,
        },
        status: {
          type: 'string',
          enum: ['active', 'archived'],
        },
        expectedRevision: {
          type: 'integer',
          minimum: 1,
        },
      },
      required: ['expectedRevision'],
      additionalProperties: false,
    },
    apiKey: {
      title: 'ApiKey',
      description:
        'List/read never returns the secret or its hash. `prefix` is a safe display fragment; `publicId` is the stable identifier.',
      type: 'object',
      properties: {
        keyId: {
          $ref: '#/$defs/id',
        },
        publicId: {
          type: 'string',
          minLength: 4,
          maxLength: 64,
        },
        prefix: {
          type: 'string',
          minLength: 2,
          maxLength: 16,
        },
        name: {
          type: 'string',
          minLength: 1,
          maxLength: 200,
        },
        workspaceId: {
          $ref: '#/$defs/id',
        },
        applicationId: {
          type: ['string', 'null'],
          maxLength: 128,
        },
        createdAt: {
          $ref: '#/$defs/timestamp',
        },
        expiresAt: {
          anyOf: [
            {
              $ref: '#/$defs/timestamp',
            },
            {
              type: 'null',
            },
          ],
        },
        lastUsedAt: {
          anyOf: [
            {
              $ref: '#/$defs/timestamp',
            },
            {
              type: 'null',
            },
          ],
        },
        status: {
          type: 'string',
          enum: ['active', 'revoked', 'expired'],
        },
        createdByAccountId: {
          $ref: '#/$defs/id',
        },
      },
      required: ['keyId', 'publicId', 'prefix', 'name', 'workspaceId', 'createdAt', 'status'],
      additionalProperties: false,
    },
    apiKeyList: {
      type: 'object',
      properties: {
        keys: {
          type: 'array',
          maxItems: 100,
          items: {
            $ref: '#/$defs/apiKey',
          },
        },
        pagination: {
          $ref: '#/$defs/pagination',
        },
      },
      required: ['keys'],
      additionalProperties: false,
    },
    apiKeyCreate: {
      type: 'object',
      properties: {
        name: {
          type: 'string',
          minLength: 1,
          maxLength: 200,
        },
        expiresAt: {
          anyOf: [
            {
              $ref: '#/$defs/timestamp',
            },
            {
              type: 'null',
            },
          ],
        },
      },
      required: ['name'],
      additionalProperties: false,
    },
    apiKeyIssued: {
      title: 'ApiKeyIssued',
      description:
        'One-time issuance response. The response must be served with Cache-Control: no-store and the secret must never be re-readable, logged, or cached.',
      type: 'object',
      properties: {
        key: {
          $ref: '#/$defs/apiKey',
        },
        secret: {
          type: 'string',
          minLength: 16,
          maxLength: 512,
        },
        warning: {
          type: 'string',
          maxLength: 300,
        },
      },
      required: ['key', 'secret'],
      additionalProperties: false,
    },
    policyRule: {
      title: 'PolicyRule',
      description:
        'The authoritative rule schema is @heimdall/contracts#policyRule and is validated server-side. The console never invents rule semantics; this projection is passed through for display and publishing.',
      type: 'object',
      additionalProperties: true,
    },
    policyVersion: {
      title: 'PolicyVersion',
      type: 'object',
      properties: {
        policyId: {
          $ref: '#/$defs/id',
        },
        workspaceId: {
          $ref: '#/$defs/id',
        },
        version: {
          type: 'string',
          minLength: 1,
          maxLength: 128,
        },
        active: {
          type: 'boolean',
        },
        rule: {
          $ref: '#/$defs/policyRule',
        },
        createdAt: {
          $ref: '#/$defs/timestamp',
        },
        createdByAccountId: {
          $ref: '#/$defs/id',
        },
        parentVersion: {
          type: ['string', 'null'],
          maxLength: 128,
        },
      },
      required: ['policyId', 'workspaceId', 'version', 'active', 'rule', 'createdAt'],
      additionalProperties: false,
    },
    policyVersionList: {
      type: 'object',
      properties: {
        versions: {
          type: 'array',
          maxItems: 200,
          items: {
            $ref: '#/$defs/policyVersion',
          },
        },
        activeVersion: {
          type: ['string', 'null'],
          maxLength: 128,
        },
        pagination: {
          $ref: '#/$defs/pagination',
        },
      },
      required: ['versions'],
      additionalProperties: false,
    },
    policyPublish: {
      type: 'object',
      properties: {
        version: {
          type: 'string',
          minLength: 1,
          maxLength: 128,
        },
        rule: {
          $ref: '#/$defs/policyRule',
        },
        expectedActiveVersion: {
          type: ['string', 'null'],
          maxLength: 128,
        },
        activate: {
          type: 'boolean',
        },
      },
      required: ['version', 'rule'],
      additionalProperties: false,
    },
    availability: {
      title: 'Availability',
      description:
        'Unknown is first-class. A missing measurement never becomes zero or `available`.',
      type: 'string',
      enum: ['available', 'unavailable', 'unknown'],
    },
    evidenceKind: {
      title: 'EvidenceKind',
      description:
        'Distinct evidence types are never collapsed into one invented score: a vendor declaration, a price snapshot, a public benchmark and a held-out Heimdall measurement are different.',
      type: 'string',
      enum: ['declared', 'price', 'measured', 'benchmark', 'unknown'],
    },
    modelView: {
      title: 'ModelView',
      description:
        'Tenant-safe model projection. Private endpoints/configs/evidence of other tenants never appear here.',
      type: 'object',
      properties: {
        candidateId: {
          $ref: '#/$defs/id',
        },
        displayName: {
          type: 'string',
          minLength: 1,
          maxLength: 200,
        },
        provider: {
          type: ['string', 'null'],
          maxLength: 120,
        },
        revision: {
          type: ['string', 'null'],
          maxLength: 128,
        },
        availability: {
          $ref: '#/$defs/availability',
        },
        unavailableReasons: {
          type: 'array',
          maxItems: 32,
          items: {
            type: 'string',
            maxLength: 120,
          },
        },
        modalities: {
          type: 'object',
          description: 'Per-modality support: unknown|verified|unsupported.',
          additionalProperties: {
            type: 'string',
            enum: ['unknown', 'verified', 'unsupported'],
          },
        },
        contextTokens: {
          type: ['integer', 'null'],
          minimum: 1,
        },
        price: {
          type: ['object', 'null'],
          properties: {
            currency: {
              type: 'string',
              minLength: 3,
              maxLength: 3,
            },
            unit: {
              type: 'string',
              maxLength: 40,
            },
            inputPerMillion: {
              type: ['string', 'null'],
              maxLength: 40,
            },
            outputPerMillion: {
              type: ['string', 'null'],
              maxLength: 40,
            },
            effectiveAt: {
              $ref: '#/$defs/timestamp',
            },
            evidence: {
              $ref: '#/$defs/evidenceKind',
            },
          },
          required: ['currency', 'unit', 'evidence'],
          additionalProperties: false,
        },
        evidenceStatus: {
          type: 'object',
          properties: {
            quality: {
              $ref: '#/$defs/evidenceKind',
            },
            latency: {
              $ref: '#/$defs/evidenceKind',
            },
            successRate: {
              $ref: '#/$defs/evidenceKind',
            },
            observedAt: {
              anyOf: [
                {
                  $ref: '#/$defs/timestamp',
                },
                {
                  type: 'null',
                },
              ],
            },
            stale: {
              type: 'boolean',
            },
          },
          required: ['quality', 'latency', 'successRate'],
          additionalProperties: false,
        },
      },
      required: ['candidateId', 'displayName', 'availability', 'evidenceStatus'],
      additionalProperties: false,
    },
    modelViewList: {
      type: 'object',
      properties: {
        models: {
          type: 'array',
          maxItems: 500,
          items: {
            $ref: '#/$defs/modelView',
          },
        },
        revision: {
          type: ['string', 'null'],
          maxLength: 128,
        },
        catalogStatus: {
          type: 'string',
          enum: ['live', 'stale', 'unavailable', 'fixture'],
        },
        pagination: {
          $ref: '#/$defs/pagination',
        },
      },
      required: ['models', 'catalogStatus'],
      additionalProperties: false,
    },
    toolDefinition: {
      title: 'ToolDefinition',
      description:
        'A tool is described and selected, never executed by Heimdall. Untrusted descriptions are rendered as text.',
      type: 'object',
      properties: {
        toolId: {
          $ref: '#/$defs/id',
        },
        workspaceId: {
          $ref: '#/$defs/id',
        },
        applicationId: {
          type: ['string', 'null'],
          maxLength: 128,
        },
        version: {
          type: 'string',
          minLength: 1,
          maxLength: 64,
        },
        description: {
          type: 'string',
          minLength: 1,
          maxLength: 4000,
        },
        inputSchema: {
          type: 'object',
          additionalProperties: true,
        },
        sideEffect: {
          type: 'string',
          enum: ['read', 'write', 'external'],
        },
        essential: {
          type: 'boolean',
        },
        bundle: {
          type: ['string', 'null'],
          maxLength: 128,
        },
        createdAt: {
          $ref: '#/$defs/timestamp',
        },
        revision: {
          type: 'integer',
          minimum: 1,
        },
      },
      required: ['toolId', 'workspaceId', 'version', 'description', 'inputSchema', 'sideEffect'],
      additionalProperties: false,
    },
    toolDefinitionWrite: {
      type: 'object',
      properties: {
        toolId: {
          $ref: '#/$defs/id',
        },
        version: {
          type: 'string',
          minLength: 1,
          maxLength: 64,
        },
        description: {
          type: 'string',
          minLength: 1,
          maxLength: 4000,
        },
        inputSchema: {
          type: 'object',
          additionalProperties: true,
        },
        sideEffect: {
          type: 'string',
          enum: ['read', 'write', 'external'],
        },
        essential: {
          type: 'boolean',
        },
        bundle: {
          type: ['string', 'null'],
          maxLength: 128,
        },
        applicationId: {
          type: ['string', 'null'],
          maxLength: 128,
        },
      },
      required: ['toolId', 'version', 'description', 'inputSchema', 'sideEffect'],
      additionalProperties: false,
    },
    toolLibraryList: {
      type: 'object',
      properties: {
        tools: {
          type: 'array',
          maxItems: 500,
          items: {
            $ref: '#/$defs/toolDefinition',
          },
        },
        pagination: {
          $ref: '#/$defs/pagination',
        },
      },
      required: ['tools'],
      additionalProperties: false,
    },
    activityStatus: {
      title: 'ActivityStatus',
      type: 'string',
      enum: [
        'completed',
        'rejected',
        'failed',
        'cancelled',
        'interrupted',
        'uncertain',
        'in_progress',
      ],
    },
    attemptSummary: {
      type: 'object',
      properties: {
        attemptId: {
          $ref: '#/$defs/id',
        },
        candidateId: {
          $ref: '#/$defs/id',
        },
        status: {
          $ref: '#/$defs/activityStatus',
        },
        startedAt: {
          $ref: '#/$defs/timestamp',
        },
        durationMs: {
          type: ['integer', 'null'],
          minimum: 0,
        },
        outputTokens: {
          type: ['integer', 'null'],
          minimum: 0,
        },
        inputTokens: {
          type: ['integer', 'null'],
          minimum: 0,
        },
        certainty: {
          type: 'string',
          enum: ['not_started', 'possibly_started', 'completed'],
        },
      },
      required: ['attemptId', 'candidateId', 'status', 'startedAt', 'certainty'],
      additionalProperties: false,
    },
    activityItem: {
      type: 'object',
      properties: {
        requestId: {
          $ref: '#/$defs/id',
        },
        workspaceId: {
          $ref: '#/$defs/id',
        },
        applicationId: {
          type: ['string', 'null'],
          maxLength: 128,
        },
        keyPublicId: {
          type: ['string', 'null'],
          maxLength: 64,
        },
        status: {
          $ref: '#/$defs/activityStatus',
        },
        selectedCandidateId: {
          type: ['string', 'null'],
          maxLength: 128,
        },
        actualCandidateId: {
          type: ['string', 'null'],
          maxLength: 128,
        },
        fallbackUsed: {
          type: 'boolean',
        },
        startedAt: {
          $ref: '#/$defs/timestamp',
        },
        durationMs: {
          type: ['integer', 'null'],
          minimum: 0,
        },
        selectedToolIds: {
          type: 'array',
          maxItems: 256,
          items: {
            type: 'string',
            maxLength: 128,
          },
        },
        outcome: {
          type: ['string', 'null'],
          maxLength: 120,
        },
        contentRetained: {
          type: 'boolean',
        },
      },
      required: ['requestId', 'workspaceId', 'status', 'startedAt', 'fallbackUsed'],
      additionalProperties: false,
    },
    activityList: {
      type: 'object',
      properties: {
        items: {
          type: 'array',
          maxItems: 100,
          items: {
            $ref: '#/$defs/activityItem',
          },
        },
        pagination: {
          $ref: '#/$defs/pagination',
        },
      },
      required: ['items'],
      additionalProperties: false,
    },
    activityDetail: {
      type: 'object',
      properties: {
        item: {
          $ref: '#/$defs/activityItem',
        },
        decisionId: {
          type: ['string', 'null'],
          maxLength: 128,
        },
        attempts: {
          type: 'array',
          maxItems: 32,
          items: {
            $ref: '#/$defs/attemptSummary',
          },
        },
        reasonCodes: {
          type: 'array',
          maxItems: 32,
          items: {
            type: 'string',
            maxLength: 64,
          },
        },
        policyVersion: {
          type: ['string', 'null'],
          maxLength: 128,
        },
        catalogRevision: {
          type: ['string', 'null'],
          maxLength: 128,
        },
        costCertainty: {
          type: 'string',
          enum: ['estimated', 'reserved', 'confirmed', 'uncertain'],
        },
        estimatedCostMinor: {
          type: ['string', 'null'],
          maxLength: 40,
        },
        confirmedCostMinor: {
          type: ['string', 'null'],
          maxLength: 40,
        },
        currency: {
          type: ['string', 'null'],
          maxLength: 3,
        },
      },
      required: ['item', 'attempts', 'costCertainty'],
      additionalProperties: false,
    },
    usageLine: {
      type: 'object',
      properties: {
        dimension: {
          type: 'string',
          maxLength: 64,
        },
        key: {
          type: ['string', 'null'],
          maxLength: 200,
        },
        requests: {
          type: 'integer',
          minimum: 0,
        },
        inputTokens: {
          type: ['integer', 'null'],
          minimum: 0,
        },
        outputTokens: {
          type: ['integer', 'null'],
          minimum: 0,
        },
        estimatedMinor: {
          type: ['string', 'null'],
          maxLength: 40,
        },
        reservedMinor: {
          type: ['string', 'null'],
          maxLength: 40,
        },
        confirmedMinor: {
          type: ['string', 'null'],
          maxLength: 40,
        },
        uncertainMinor: {
          type: ['string', 'null'],
          maxLength: 40,
        },
        classifierMinor: {
          type: ['string', 'null'],
          maxLength: 40,
        },
      },
      required: ['dimension', 'requests'],
      additionalProperties: false,
    },
    usageSummary: {
      title: 'UsageSummary',
      description:
        'Estimate, reservation, confirmed and uncertain spend are separate. Missing cost stays unknown (null), never zero. Mixed-currency summation is refused.',
      type: 'object',
      properties: {
        workspaceId: {
          $ref: '#/$defs/id',
        },
        from: {
          $ref: '#/$defs/timestamp',
        },
        to: {
          $ref: '#/$defs/timestamp',
        },
        timezone: {
          type: 'string',
          maxLength: 64,
        },
        currency: {
          type: 'string',
          minLength: 3,
          maxLength: 3,
        },
        lines: {
          type: 'array',
          maxItems: 500,
          items: {
            $ref: '#/$defs/usageLine',
          },
        },
        unknownCostRequests: {
          type: 'integer',
          minimum: 0,
        },
        mixedCurrencyDetected: {
          type: 'boolean',
        },
      },
      required: ['workspaceId', 'from', 'to', 'currency', 'lines', 'unknownCostRequests'],
      additionalProperties: false,
    },
    limitKind: {
      title: 'LimitKind',
      type: 'string',
      enum: ['hard-cap', 'soft-target', 'rate', 'concurrency'],
    },
    limit: {
      type: 'object',
      properties: {
        limitId: {
          $ref: '#/$defs/id',
        },
        workspaceId: {
          $ref: '#/$defs/id',
        },
        kind: {
          $ref: '#/$defs/limitKind',
        },
        scope: {
          type: 'string',
          enum: ['workspace', 'application', 'key'],
        },
        scopeId: {
          type: ['string', 'null'],
          maxLength: 128,
        },
        currency: {
          type: ['string', 'null'],
          maxLength: 3,
        },
        amountMinor: {
          type: ['string', 'null'],
          maxLength: 40,
        },
        enforced: {
          type: 'boolean',
        },
      },
      required: ['limitId', 'workspaceId', 'kind', 'scope', 'enforced'],
      additionalProperties: false,
    },
    limitList: {
      type: 'object',
      properties: {
        limits: {
          type: 'array',
          maxItems: 200,
          items: {
            $ref: '#/$defs/limit',
          },
        },
      },
      required: ['limits'],
      additionalProperties: false,
    },
    limitUpdate: {
      description:
        'Only restrictive changes are accepted by the server. Demo billing and mock top-ups never change these values.',
      type: 'object',
      properties: {
        limitId: {
          $ref: '#/$defs/id',
        },
        amountMinor: {
          type: ['string', 'null'],
          maxLength: 40,
        },
        enabled: {
          type: 'boolean',
        },
      },
      required: ['limitId'],
      additionalProperties: false,
    },
    connectionProvider: {
      title: 'ConnectionProvider',
      type: 'string',
      enum: ['openrouter', 'openai', 'anthropic', 'openai-compatible'],
    },
    connectionStatus: {
      type: 'string',
      enum: ['unverified', 'ready', 'invalid', 'revoked'],
    },
    connection: {
      title: 'Connection',
      description:
        'Provider/model identity is separate from endpoint configuration. Secrets are write-only: no list/read ever returns a secret value, and it is excluded from logs, cache, export and support.',
      type: 'object',
      properties: {
        connectionId: {
          $ref: '#/$defs/id',
        },
        workspaceId: {
          $ref: '#/$defs/id',
        },
        applicationId: {
          type: ['string', 'null'],
          maxLength: 128,
        },
        provider: {
          $ref: '#/$defs/connectionProvider',
        },
        label: {
          type: 'string',
          minLength: 1,
          maxLength: 200,
        },
        baseUrl: {
          type: ['string', 'null'],
          maxLength: 400,
        },
        models: {
          type: 'array',
          maxItems: 200,
          items: {
            type: 'string',
            maxLength: 200,
          },
        },
        status: {
          $ref: '#/$defs/connectionStatus',
        },
        fundingMode: {
          type: 'string',
          enum: ['byok', 'platform'],
        },
        secretVersion: {
          type: 'integer',
          minimum: 1,
        },
        createdAt: {
          $ref: '#/$defs/timestamp',
        },
        lastTestedAt: {
          anyOf: [
            {
              $ref: '#/$defs/timestamp',
            },
            {
              type: 'null',
            },
          ],
        },
        lastTestResult: {
          type: ['string', 'null'],
          maxLength: 400,
        },
      },
      required: [
        'connectionId',
        'workspaceId',
        'provider',
        'label',
        'models',
        'status',
        'fundingMode',
        'secretVersion',
        'createdAt',
      ],
      additionalProperties: false,
    },
    connectionList: {
      type: 'object',
      properties: {
        connections: {
          type: 'array',
          maxItems: 100,
          items: {
            $ref: '#/$defs/connection',
          },
        },
      },
      required: ['connections'],
      additionalProperties: false,
    },
    connectionCreate: {
      description:
        'The secret is accepted once and never returned. Hosted endpoints cannot target loopback/private/link-local/metadata addresses; custom endpoints are SSRF-validated. Platform-funded mode is separate and default-off.',
      type: 'object',
      properties: {
        provider: {
          $ref: '#/$defs/connectionProvider',
        },
        label: {
          type: 'string',
          minLength: 1,
          maxLength: 200,
        },
        baseUrl: {
          type: ['string', 'null'],
          maxLength: 400,
        },
        models: {
          type: 'array',
          maxItems: 200,
          items: {
            type: 'string',
            maxLength: 200,
          },
        },
        secret: {
          type: 'string',
          minLength: 8,
          maxLength: 4096,
        },
        fundingMode: {
          type: 'string',
          enum: ['byok', 'platform'],
        },
        applicationId: {
          type: ['string', 'null'],
          maxLength: 128,
        },
        allowPrivateNetwork: {
          type: 'boolean',
        },
      },
      required: ['provider', 'label', 'models', 'secret', 'fundingMode'],
      additionalProperties: false,
    },
    connectionRotate: {
      type: 'object',
      properties: {
        secret: {
          type: 'string',
          minLength: 8,
          maxLength: 4096,
        },
        expectedSecretVersion: {
          type: 'integer',
          minimum: 1,
        },
      },
      required: ['secret', 'expectedSecretVersion'],
      additionalProperties: false,
    },
    connectionTest: {
      description:
        'A test may incur a provider charge; it obeys the same limits as a normal call and never forwards the credential to an unvalidated redirected host.',
      type: 'object',
      properties: {
        ok: {
          type: 'boolean',
        },
        latencyMs: {
          type: ['integer', 'null'],
          minimum: 0,
        },
        checkedAt: {
          $ref: '#/$defs/timestamp',
        },
        detail: {
          type: 'string',
          maxLength: 400,
        },
        possibleCost: {
          type: 'boolean',
        },
      },
      required: ['ok', 'checkedAt', 'possibleCost'],
      additionalProperties: false,
    },
    demoPlan: {
      type: 'object',
      properties: {
        planId: {
          $ref: '#/$defs/id',
        },
        name: {
          type: 'string',
          minLength: 1,
          maxLength: 120,
        },
        description: {
          type: 'string',
          maxLength: 400,
        },
        demoOnly: {
          type: 'boolean',
        },
      },
      required: ['planId', 'name', 'demoOnly'],
      additionalProperties: false,
    },
    demoPlanList: {
      type: 'object',
      properties: {
        plans: {
          type: 'array',
          maxItems: 20,
          items: {
            $ref: '#/$defs/demoPlan',
          },
        },
        notice: {
          type: 'string',
          maxLength: 300,
        },
      },
      required: ['plans', 'notice'],
      additionalProperties: false,
    },
    demoPayment: {
      type: 'object',
      properties: {
        paymentId: {
          $ref: '#/$defs/id',
        },
        kind: {
          type: 'string',
          enum: ['top-up', 'subscription', 'refund'],
        },
        amountMinor: {
          type: 'string',
          maxLength: 40,
        },
        currency: {
          type: 'string',
          minLength: 3,
          maxLength: 3,
        },
        status: {
          type: 'string',
          enum: ['succeeded', 'declined', 'pending', 'cancelled'],
        },
        createdAt: {
          $ref: '#/$defs/timestamp',
        },
        demoOnly: {
          type: 'boolean',
        },
        idempotencyKey: {
          type: ['string', 'null'],
          maxLength: 200,
        },
      },
      required: ['paymentId', 'kind', 'amountMinor', 'currency', 'status', 'createdAt', 'demoOnly'],
      additionalProperties: false,
    },
    demoPaymentList: {
      type: 'object',
      properties: {
        payments: {
          type: 'array',
          maxItems: 200,
          items: {
            $ref: '#/$defs/demoPayment',
          },
        },
        demoBalanceMinor: {
          type: 'string',
          maxLength: 40,
        },
        currency: {
          type: 'string',
          minLength: 3,
          maxLength: 3,
        },
        notice: {
          type: 'string',
          maxLength: 300,
        },
        pagination: {
          $ref: '#/$defs/pagination',
        },
      },
      required: ['payments', 'demoBalanceMinor', 'currency', 'notice'],
      additionalProperties: false,
    },
    demoCheckoutRequest: {
      description:
        'No card/bank details are ever collected. The outcome is simulated deterministically.',
      type: 'object',
      properties: {
        planId: {
          type: ['string', 'null'],
          maxLength: 120,
        },
        topUpMinor: {
          type: ['string', 'null'],
          maxLength: 40,
        },
        currency: {
          type: 'string',
          minLength: 3,
          maxLength: 3,
        },
        scenario: {
          type: 'string',
          enum: ['success', 'declined', 'pending', 'cancelled'],
        },
        idempotencyKey: {
          type: 'string',
          minLength: 1,
          maxLength: 200,
        },
      },
      required: ['currency', 'scenario', 'idempotencyKey'],
      additionalProperties: false,
    },
    demoCheckoutResult: {
      type: 'object',
      properties: {
        payment: {
          $ref: '#/$defs/demoPayment',
        },
        demoBalanceMinor: {
          type: 'string',
          maxLength: 40,
        },
        notice: {
          type: 'string',
          maxLength: 300,
        },
        credited: {
          type: 'boolean',
        },
      },
      required: ['payment', 'demoBalanceMinor', 'notice', 'credited'],
      additionalProperties: false,
    },
    auditEvent: {
      type: 'object',
      properties: {
        auditId: {
          $ref: '#/$defs/id',
        },
        workspaceId: {
          $ref: '#/$defs/id',
        },
        actorAccountId: {
          type: ['string', 'null'],
          maxLength: 128,
        },
        actorKeyPublicId: {
          type: ['string', 'null'],
          maxLength: 64,
        },
        action: {
          type: 'string',
          minLength: 1,
          maxLength: 120,
        },
        resourceType: {
          type: 'string',
          maxLength: 60,
        },
        resourceId: {
          type: ['string', 'null'],
          maxLength: 128,
        },
        at: {
          $ref: '#/$defs/timestamp',
        },
        summary: {
          type: 'string',
          maxLength: 400,
        },
      },
      required: ['auditId', 'workspaceId', 'action', 'resourceType', 'at', 'summary'],
      additionalProperties: false,
    },
    auditList: {
      type: 'object',
      properties: {
        events: {
          type: 'array',
          maxItems: 200,
          items: {
            $ref: '#/$defs/auditEvent',
          },
        },
        pagination: {
          $ref: '#/$defs/pagination',
        },
      },
      required: ['events'],
      additionalProperties: false,
    },
    featureFlag: {
      title: 'FeatureFlag',
      description:
        'Safe client projection only: the effective decision for this trusted context. Clients cannot select a user/region to bypass a rule.',
      type: 'object',
      properties: {
        flagId: {
          $ref: '#/$defs/id',
        },
        enabled: {
          type: 'boolean',
        },
        source: {
          type: 'string',
          enum: ['default', 'platform', 'region', 'tenant', 'user'],
        },
        reason: {
          type: 'string',
          maxLength: 300,
        },
        revision: {
          type: 'string',
          maxLength: 128,
        },
      },
      required: ['flagId', 'enabled', 'source'],
      additionalProperties: false,
    },
    featureFlagProjection: {
      type: 'object',
      properties: {
        flags: {
          type: 'array',
          maxItems: 500,
          items: {
            $ref: '#/$defs/featureFlag',
          },
        },
        revision: {
          type: 'string',
          maxLength: 128,
        },
      },
      required: ['flags'],
      additionalProperties: false,
    },
  },
};

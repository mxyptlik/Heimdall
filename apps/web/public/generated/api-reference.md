# API reference (generated)

Generated from the contract operation maps. Do not edit by hand; run `pnpm --filter @heimdall/docs generate`.

## `/console/v1/auth/methods`

### GET `getAuthMethods`

- **Auth:** public
- **Response:** `authMethods`
- **Errors:** `INTERNAL`

## `/console/v1/invitations/{token}/accept`

### POST `acceptInvitation`

- **Auth:** session
- **Response:** `membership`
- **Errors:** `UNAUTHENTICATED`, `INVALID_REQUEST`, `GONE`

## `/console/v1/profile`

### GET `getProfile`

- **Auth:** session
- **Response:** `profile`
- **Errors:** `UNAUTHENTICATED`

### PATCH `updateProfile`

- **Auth:** session
- **Request:** `profileUpdate`
- **Response:** `profile`
- **Errors:** `UNAUTHENTICATED`, `INVALID_REQUEST`

## `/console/v1/session`

### GET `getSession`

- **Auth:** session
- **Response:** `sessionContext`
- **Errors:** `UNAUTHENTICATED`, `SESSION_EXPIRED`

## `/console/v1/workspaces`

### GET `listWorkspaces`

- **Auth:** session
- **Response:** `workspaceList`
- **Errors:** `UNAUTHENTICATED`

## `/console/v1/workspaces/{workspaceId}`

### GET `getWorkspace`

- **Auth:** session+member
- **Response:** `workspace`
- **Errors:** `UNAUTHENTICATED`, `FORBIDDEN`, `NOT_FOUND`

## `/console/v1/workspaces/{workspaceId}/activity`

### GET `listActivity`

- **Auth:** session+member
- **Response:** `activityList`
- **Errors:** `UNAUTHENTICATED`, `FORBIDDEN`

## `/console/v1/workspaces/{workspaceId}/activity/{requestId}`

### GET `getActivityDetail`

- **Auth:** session+member
- **Response:** `activityDetail`
- **Errors:** `UNAUTHENTICATED`, `FORBIDDEN`, `NOT_FOUND`

## `/console/v1/workspaces/{workspaceId}/applications`

### GET `listApplications`

- **Auth:** session+member
- **Response:** `applicationList`
- **Errors:** `UNAUTHENTICATED`, `FORBIDDEN`

### POST `createApplication`

- **Auth:** session+developer
- **Request:** `applicationCreate`
- **Response:** `application`
- **Errors:** `UNAUTHENTICATED`, `FORBIDDEN`, `INVALID_REQUEST`, `CONFLICT`

## `/console/v1/workspaces/{workspaceId}/applications/{applicationId}`

### GET `getApplication`

- **Auth:** session+member
- **Response:** `application`
- **Errors:** `UNAUTHENTICATED`, `FORBIDDEN`, `NOT_FOUND`

### PATCH `updateApplication`

- **Auth:** session+developer
- **Request:** `applicationUpdate`
- **Response:** `application`
- **Errors:** `UNAUTHENTICATED`, `FORBIDDEN`, `INVALID_REQUEST`, `CONFLICT`

## `/console/v1/workspaces/{workspaceId}/applications/{applicationId}/keys`

### GET `listKeys`

- **Auth:** session+developer
- **Response:** `apiKeyList`
- **Errors:** `UNAUTHENTICATED`, `FORBIDDEN`

### POST `createKey`

- **Auth:** session+developer
- **Request:** `apiKeyCreate`
- **Response:** `apiKeyIssued`
- **Errors:** `UNAUTHENTICATED`, `FORBIDDEN`, `INVALID_REQUEST`

## `/console/v1/workspaces/{workspaceId}/applications/{applicationId}/keys/{keyId}/revoke`

### POST `revokeKey`

- **Auth:** session+developer
- **Response:** `apiKey`
- **Errors:** `UNAUTHENTICATED`, `FORBIDDEN`, `NOT_FOUND`, `CONFLICT`

## `/console/v1/workspaces/{workspaceId}/audit`

### GET `listAudit`

- **Auth:** session+ownerOrAdmin
- **Response:** `auditList`
- **Errors:** `UNAUTHENTICATED`, `FORBIDDEN`

## `/console/v1/workspaces/{workspaceId}/billing/checkout`

### POST `demoCheckout`

- **Auth:** session+ownerOrAdmin
- **Request:** `demoCheckoutRequest`
- **Response:** `demoCheckoutResult`
- **Errors:** `UNAUTHENTICATED`, `FORBIDDEN`, `INVALID_REQUEST`, `CONFLICT`

## `/console/v1/workspaces/{workspaceId}/billing/history`

### GET `listDemoPayments`

- **Auth:** session+member
- **Response:** `demoPaymentList`
- **Errors:** `UNAUTHENTICATED`, `FORBIDDEN`

## `/console/v1/workspaces/{workspaceId}/billing/plans`

### GET `listDemoPlans`

- **Auth:** session+member
- **Response:** `demoPlanList`
- **Errors:** `UNAUTHENTICATED`, `FORBIDDEN`

## `/console/v1/workspaces/{workspaceId}/connections`

### GET `listConnections`

- **Auth:** session+developer
- **Response:** `connectionList`
- **Errors:** `UNAUTHENTICATED`, `FORBIDDEN`

### POST `createConnection`

- **Auth:** session+developer
- **Request:** `connectionCreate`
- **Response:** `connection`
- **Errors:** `UNAUTHENTICATED`, `FORBIDDEN`, `INVALID_REQUEST`, `ENDPOINT_REJECTED`, `CONFLICT`

## `/console/v1/workspaces/{workspaceId}/connections/{connectionId}/revoke`

### POST `revokeConnection`

- **Auth:** session+ownerOrAdmin
- **Response:** `connection`
- **Errors:** `UNAUTHENTICATED`, `FORBIDDEN`, `NOT_FOUND`

## `/console/v1/workspaces/{workspaceId}/connections/{connectionId}/rotate`

### POST `rotateConnection`

- **Auth:** session+ownerOrAdmin
- **Request:** `connectionRotate`
- **Response:** `connection`
- **Errors:** `UNAUTHENTICATED`, `FORBIDDEN`, `NOT_FOUND`, `INVALID_REQUEST`

## `/console/v1/workspaces/{workspaceId}/connections/{connectionId}/test`

### POST `testConnection`

- **Auth:** session+developer
- **Response:** `connectionTest`
- **Errors:** `UNAUTHENTICATED`, `FORBIDDEN`, `NOT_FOUND`, `PROVIDER_UNAVAILABLE`

## `/console/v1/workspaces/{workspaceId}/feature-flags`

### GET `listFeatureFlags`

- **Auth:** session+member
- **Response:** `featureFlagProjection`
- **Errors:** `UNAUTHENTICATED`, `FORBIDDEN`

## `/console/v1/workspaces/{workspaceId}/invitations`

### POST `createInvitation`

- **Auth:** session+ownerOrAdmin
- **Request:** `invitationCreate`
- **Response:** `invitation`
- **Errors:** `UNAUTHENTICATED`, `FORBIDDEN`, `INVALID_REQUEST`, `CONFLICT`

## `/console/v1/workspaces/{workspaceId}/limits`

### GET `getLimits`

- **Auth:** session+member
- **Response:** `limitList`
- **Errors:** `UNAUTHENTICATED`, `FORBIDDEN`

### PATCH `updateLimits`

- **Auth:** session+ownerOrAdmin
- **Request:** `limitUpdate`
- **Response:** `limitList`
- **Errors:** `UNAUTHENTICATED`, `FORBIDDEN`, `INVALID_REQUEST`

## `/console/v1/workspaces/{workspaceId}/members`

### GET `listMembers`

- **Auth:** session+member
- **Response:** `memberList`
- **Errors:** `UNAUTHENTICATED`, `FORBIDDEN`

## `/console/v1/workspaces/{workspaceId}/models`

### GET `listModels`

- **Auth:** session+member
- **Response:** `modelViewList`
- **Errors:** `UNAUTHENTICATED`, `FORBIDDEN`, `CATALOG_UNAVAILABLE`

## `/console/v1/workspaces/{workspaceId}/policies`

### GET `listPolicies`

- **Auth:** session+member
- **Response:** `policyVersionList`
- **Errors:** `UNAUTHENTICATED`, `FORBIDDEN`

## `/console/v1/workspaces/{workspaceId}/policies/publish`

### POST `publishPolicy`

- **Auth:** session+developer
- **Request:** `policyPublish`
- **Response:** `policyVersion`
- **Errors:** `UNAUTHENTICATED`, `FORBIDDEN`, `INVALID_REQUEST`, `CONFLICT`, `POLICY_WIDENING_DENIED`

## `/console/v1/workspaces/{workspaceId}/policies/{version}`

### GET `getPolicy`

- **Auth:** session+member
- **Response:** `policyVersion`
- **Errors:** `UNAUTHENTICATED`, `FORBIDDEN`, `NOT_FOUND`

## `/console/v1/workspaces/{workspaceId}/tools`

### GET `listTools`

- **Auth:** session+member
- **Response:** `toolLibraryList`
- **Errors:** `UNAUTHENTICATED`, `FORBIDDEN`

### POST `createTool`

- **Auth:** session+developer
- **Request:** `toolDefinitionWrite`
- **Response:** `toolDefinition`
- **Errors:** `UNAUTHENTICATED`, `FORBIDDEN`, `INVALID_REQUEST`, `CONFLICT`

## `/console/v1/workspaces/{workspaceId}/usage`

### GET `getUsage`

- **Auth:** session+member
- **Response:** `usageSummary`
- **Errors:** `UNAUTHENTICATED`, `FORBIDDEN`


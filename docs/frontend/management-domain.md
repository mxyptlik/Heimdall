# Management domain and permission model (FE005)

Date: 2026-09-25. Depends on FE002 (backend truth) and FE003 (journeys/route inventory). This
specifies the resource hierarchy, principals and the action-by-role matrix that FE010 contracts,
FE016/FE017 services and every console screen must enforce **server-side**. The UI never supplies
`tenantId` or `applicationId` as authority; both are derived from the authenticated session or key.

## 1. Resource hierarchy

```
Account (human identity, IdP-owned credentials)
  └─ Membership (account × workspace × role)         [tenant-linked]
Workspace (= tenant) —— platform operations are a SEPARATE domain (FE072)
  ├─ Invitation (email → role, single-use, bounded)
  ├─ Application (coding-agent | chat | rag; environment label; policy binding)
  │    ├─ Machine key(s)      (scoped to application)
  │    ├─ Provider connection (BYOK; endpoint + model identity; write-only secret)
  │    └─ Tool library entries (definitions only; never executable)
  ├─ Policy version (immutable; restrictive-only)
  ├─ Activity (request → decision → attempt → caller outcome)
  ├─ Usage / limits (reservation, confirmed, uncertain, classifier/retry cost)
  ├─ Audit event (actor, action, resource, time; no secrets)
  └─ Support ticket (customer-visible messages + operator-only internal notes)
```

- **Workspace = tenant.** One human may belong to several workspaces; membership scopes every read
  and write.
- **Application** is the unit that binds a policy version and machine keys. Application isolation
  must be enforceable **before** application-scoped keys are exposed.
- **Environment label** (e.g. `production`, `staging`) is a label, not an enforced isolation
  boundary, until a documented per-environment policy binding exists. Do not claim isolation the
  backend does not enforce.

## 2. Principals

| Principal         | Identity                                         | Authority source                                           | Notes                                                                |
| ----------------- | ------------------------------------------------ | ---------------------------------------------------------- | -------------------------------------------------------------------- |
| Human (account)   | IdP subject                                      | Workspace membership role                                  | Credentials belong to the IdP, not Heimdall                          |
| Machine (API key) | Key digest                                       | Tenant (+ application) scope on the key                    | No human identity; cannot act in the console                         |
| Platform operator | Verified founder/platform role                   | Configured verified-email bootstrap or explicit account ID | Separate from workspace roles; arbitrary email matches grant nothing |
| Platform support  | Granted support role                             | Operator grant                                             | Can see tickets and support metadata only                            |
| Self-host admin   | Local bootstrap in the operator's own deployment | Local configuration                                        | Not a hosted platform role                                           |

`isAdmin` on a gateway API key is **not** platform authority and must never gate console or platform
administration. A configured bootstrap email grants initial access only when the identity provider
asserts `email_verified=true`; an unconfigured email match never grants administrator rights.

## 3. Roles and capability matrix

Roles: **Owner**, **Admin**, **Developer**, **Viewer**. `R` read, `W` write, `E` export,
`-` denied. All writes are also subject to reauthentication where marked **†** (privileged).

| Resource / action                           | Owner | Admin            | Developer     | Viewer        |
| ------------------------------------------- | ----- | ---------------- | ------------- | ------------- |
| Workspace profile (read)                    | R     | R                | R             | R             |
| Workspace profile (update)                  | W†    | W                | -             | -             |
| Members (list)                              | R     | R                | R             | R             |
| Invite / revoke invite                      | W     | W                | -             | -             |
| Change member role                          | W     | W                | -             | -             |
| Remove member                               | W     | W (not an Owner) | -             | -             |
| Transfer ownership / delete workspace       | W†    | -                | -             | -             |
| Applications (list/detail)                  | R     | R                | R             | R             |
| Applications (create/update/archive)        | W     | W                | W             | -             |
| Application policy binding                  | W     | W                | -             | -             |
| Policies (list/read/diff)                   | R     | R                | R             | R             |
| Policies (draft/publish/rollback)           | W     | W                | W             | -             |
| Keys (list metadata)                        | R     | R                | R (own app)   | -             |
| Keys (create/rotate/revoke)                 | W†    | W†               | W (own app)   | -             |
| Provider connections (list/status)          | R     | R                | R             | -             |
| Provider connections (create/rotate/revoke) | W†    | W†               | W (own app)   | -             |
| Tool library (read)                         | R     | R                | R             | R             |
| Tool library (write/import)                 | W     | W                | W             | -             |
| Activity (list/detail)                      | R     | R                | R (own scope) | R (own scope) |
| Activity (export, metadata)                 | E     | E                | E (own scope) | -             |
| Usage / limits (read)                       | R     | R                | R             | R             |
| Limits (restrictive update)                 | W     | W                | -             | -             |
| Mock billing (view/simulate)                | W     | W                | -             | -             |
| Audit (read/export)                         | R/E   | R/E              | -             | -             |
| Data export / account deletion              | W†    | -                | -             | -             |
| Support ticket (own workspace)              | R/W   | R/W              | R/W (own)     | R (own)       |
| Platform admin surfaces (`/admin/*`)        | -     | -                | -             | -             |

Platform roles (separate domain, FE072): **Founder/Platform Admin** and **Support Agent**. Support
agents get ticket operations only; they do **not** gain model/key/policy administration or arbitrary
platform control.

## 4. Invariants

1. **Authority is derived, never submitted.** `tenantId`/`applicationId` come from the session or the
   key digest; a body field claiming either is rejected.
2. **Last owner protection.** Removing or demoting the final Owner is refused (workspace cannot be
   left ownerless). Ownership transfer is explicit and reauthenticated.
3. **Removed members lose access immediately.** Subsequent requests with a removed membership fail;
   short-lived caches are scoped by workspace and cleared on switch/logout.
4. **Key scope.** A machine key acts only within its tenant and (when set) its application. A key
   for application A must fail against B.
5. **Secrets are write-only.** Provider/key secrets are never returned by list/detail, never logged,
   never exported, never cached, never placed in `localStorage`, and are masked in the UI.
6. **No privilege escalation via client fields.** Role changes validate against the actor's role and
   the target's current role; a lower role cannot grant a higher one.
7. **Platform ≠ workspace.** No workspace role grants `/admin/*` authority; no platform role silently
   gains tenant data beyond the support scope granted.

## 5. Audit and privacy ownership

- Every state change records an audit event: actor (account or key id, not secret), action, resource
  type/id, workspace, timestamp, and a redacted change summary. Secret values and raw prompts are
  never recorded.
- Audit is readable/exportable by Owner/Admin only, bounded and paginated.
- Data export and deletion are Owner actions with reauthentication and confirmation; deletion has a
  visible job status and cannot silently "succeed" without effect.
- Retention values are operator configuration (final-activation decision); the UI shows the
  configured value and does not invent one.

## 6. Self-host bootstrap

A self-hosted deployment provisions its first operator through a restricted local bootstrap (not a
hosted signup) and then configures local identity. The hosted platform's founder bootstrap
(`favoursam49@gmail.com`, operator configuration only) is provisioned only after identity
verification and never by matching an email string.

## 7. Hand-off to FE010

FE010 turns this into `/console/v1` schemas and OpenAPI operations: identity/profile, workspaces and
memberships, applications, keys, policies, model views, tools, connections, activity, usage/limits,
audit/data controls and mock billing — each with auth, body, response and typed errors, pagination,
ETags/preconditions, and a sandbox namespace isolated from production funds and caps.

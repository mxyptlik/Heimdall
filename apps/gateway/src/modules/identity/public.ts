// Identity module public interface (FE015/FE016). Composition roots import the
// Postgres adapters directly; other modules use this surface only.
export * from './domain/identity.js';
export * from './domain/permissions.js';
export * from './application/service.js';
export * from './application/password-auth.js';
export * from './application/workspaces.js';
export * from './application/applications.js';
export * from './application/keys.js';
export * from './adapters/oidc.js';
export * from './adapters/password-postgres.js';

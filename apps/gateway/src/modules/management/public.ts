export const MANAGEMENT_MODULE = 'management';
export * from './domain/management.js';
export * from './application/management.js';
export type {
  AuditRow,
  ClosureRow,
  DataJobRow,
  RetentionPolicy,
  ManagementStore,
} from './adapters/postgres.js';

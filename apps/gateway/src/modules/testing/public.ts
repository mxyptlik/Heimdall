// Paid-test budget module public interface (FE073).
export const TESTING_MODULE = 'testing';
export * from './domain/budget.js';
export * from './application/budget.js';
export type { TestBudgetStore } from './adapters/postgres.js';
export { createTestBudgetStore } from './adapters/postgres.js';

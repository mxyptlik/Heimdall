export const SUPPORT_MODULE = 'support';
export * from './domain/support.js';
export * from './application/support.js';
export type {
  SupportStore,
  TicketRow,
  TicketDetail,
  MessageRow,
  EventRow,
} from './adapters/postgres.js';

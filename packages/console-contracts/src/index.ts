// Console contracts (FE010) public entrypoint. Browser/presentation boundary
// only: versioned `/console/v1` schemas over the gateway modular monolith.
// Inference request/result DTOs live in `@heimdall/contracts` and are not
// redefined here. This package never imports gateway internals.
export * from './generated/types.js';
export * from './generated/operation-ids.js';
export * from './errors.js';
export * from './validate.js';

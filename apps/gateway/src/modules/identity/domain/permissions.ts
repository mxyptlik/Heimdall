// Role capability matrix (FE005/FE016). Pure and total: a capability is allowed
// only when the matrix says so. The server enforces this; the UI only reflects it.

export type Role = 'owner' | 'admin' | 'developer' | 'viewer';

export type Capability =
  | 'workspace:read'
  | 'workspace:update'
  | 'workspace:transfer'
  | 'member:read'
  | 'member:invite'
  | 'member:role'
  | 'member:remove'
  | 'application:read'
  | 'application:write'
  | 'policy:read'
  | 'policy:publish'
  | 'key:read'
  | 'key:write'
  | 'connection:read'
  | 'connection:write'
  | 'tool:read'
  | 'tool:write'
  | 'activity:read'
  | 'activity:export'
  | 'usage:read'
  | 'limits:write'
  | 'billing:demo'
  | 'audit:read'
  | 'data:delete'
  | 'support:write';

const ALL_BUT_TRANSFER: readonly Capability[] = [
  'workspace:read',
  'workspace:update',
  'member:read',
  'member:invite',
  'member:role',
  'member:remove',
  'application:read',
  'application:write',
  'policy:read',
  'policy:publish',
  'key:read',
  'key:write',
  'connection:read',
  'connection:write',
  'tool:read',
  'tool:write',
  'activity:read',
  'activity:export',
  'usage:read',
  'limits:write',
  'billing:demo',
  'audit:read',
  'support:write',
];

const MATRIX: Record<Role, readonly Capability[]> = {
  owner: [...ALL_BUT_TRANSFER, 'data:delete', 'workspace:transfer'],
  admin: ALL_BUT_TRANSFER,
  developer: [
    'workspace:read',
    'member:read',
    'application:read',
    'application:write',
    'policy:read',
    'policy:publish',
    'key:read',
    'key:write',
    'connection:read',
    'connection:write',
    'tool:read',
    'tool:write',
    'activity:read',
    'activity:export',
    'usage:read',
  ],
  viewer: [
    'workspace:read',
    'member:read',
    'application:read',
    'policy:read',
    'tool:read',
    'activity:read',
    'usage:read',
  ],
};

export function can(role: Role, capability: Capability): boolean {
  return MATRIX[role].includes(capability);
}

export function capabilitiesFor(role: Role): readonly Capability[] {
  return MATRIX[role];
}

/** Assignable roles: ownership transfer is separate and never a bulk invite. */
export const INVITABLE_ROLES: readonly Exclude<Role, 'owner'>[] = ['admin', 'developer', 'viewer'];

export function isRole(value: unknown): value is Role {
  return value === 'owner' || value === 'admin' || value === 'developer' || value === 'viewer';
}

/**
 * Role change authorization: an actor may assign only roles at or below their
 * own authority, and never grant ownership here. Admins cannot modify owners.
 */
export function canAssignRole(actor: Role, targetCurrent: Role, next: Role): boolean {
  if (next === 'owner') return false;
  if (actor === 'owner') return true;
  if (actor === 'admin') {
    return targetCurrent !== 'owner';
  }
  return false;
}

export function canRemoveMember(actor: Role, targetCurrent: Role): boolean {
  if (actor === 'owner') return true;
  if (actor === 'admin') return targetCurrent !== 'owner';
  return false;
}

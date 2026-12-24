/** How a change on a page went. */
export interface ActionState {
  readonly ok: boolean;
  readonly message: string;
  /** One-time values (an issued key secret) that must never be persisted. */
  readonly secret?: string;
  /** Something to pass on, such as a link, which must stay on screen until copied. */
  readonly copy?: string;
}

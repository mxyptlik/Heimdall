import type { Key, KeyEvent, RequestState, Role, Usage } from './workspace-api';

/** Heimdall's own names for things, as words a person would use. */

/** `1.500000000` as `$1.50`, keeping any smaller amounts that matter. */
export function dollars(amount: string): string {
  const [whole = '0', fraction = ''] = amount.split('.');
  return `$${whole}.${fraction.replace(/0+$/, '').padEnd(2, '0')}`;
}

export const count = (number: number) => number.toLocaleString('en');

export const USAGE_PERIODS: Record<string, string> = {
  day: 'Last 24 hours',
  week: 'Last 7 days',
  month: 'Last 30 days',
  year: 'Last 12 months',
};
/** The ways to split usage, and what is shown when the server has no name for a part. */
export const USAGE_BY: Record<string, { name: string; none: string }> = {
  model: { name: 'Model', none: 'No model answered' },
  key: { name: 'Key', none: 'No key' },
  person: { name: 'Person', none: 'Not a current member, or the server’s own key' },
  task: { name: 'Kind of work', none: 'Not recognised' },
  connection: { name: 'Connection', none: 'No connection recorded' },
};
export function usageGroupName(by: string, group: Usage['groups'][number]): string {
  if (group.id === 'task-reader') return 'Recognising tasks';
  if (group.id === null) return USAGE_BY[by]?.none ?? '—';
  const name = group.name ?? group.id;
  return by === 'task' ? words(name) : name;
}

/** The hour, day or month a bar stands for, in UTC like the server counts them. */
export function stepName(at: string, step: Usage['step']): string {
  const parts: Record<Usage['step'], Intl.DateTimeFormatOptions> = {
    hour: { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false },
    day: { day: 'numeric', month: 'short' },
    month: { month: 'short', year: 'numeric' },
  };
  return new Intl.DateTimeFormat('en-GB', { ...parts[step], timeZone: 'UTC' }).format(new Date(at));
}

/** `sql-hard` or `best_value` as words. */
export const words = (name: string | null) => (name ? name.replaceAll(/[_-]/g, ' ') : '—');

export const ROLE_TEXT: Record<Role, { name: string; can: string }> = {
  viewer: {
    name: 'Viewer',
    can: 'Sees spending, people and the list of requests. Changes nothing.',
  },
  developer: { name: 'Developer', can: 'Also makes API keys, and manages their own.' },
  admin: { name: 'Admin', can: 'Also manages every key, the models and other people.' },
  owner: { name: 'Owner', can: 'Can do everything, including naming other owners.' },
};

export const ACCESS_TEXT: Record<Key['access'], { name: string; can: string }> = {
  call: { name: 'Use models', can: 'For an app or agent. It sees only its own requests.' },
  read: {
    name: 'Only see requests',
    can: 'For a dashboard or report. It cannot use models, so it cannot spend.',
  },
  full: { name: 'Both', can: 'Uses models, and sees the requests of every key.' },
};

export const KEY_STATUS: Record<Key['status'], string> = {
  active: 'Working',
  paused: 'Paused',
  expired: 'Expired',
  revoked: 'Revoked',
};

export const SETTING_TEXT: Record<string, { name: string; can: string }> = {
  best: { name: 'Best quality', can: 'Always the strongest model. Costs the most.' },
  balanced: {
    name: 'Balanced',
    can: 'The cheapest model that is almost as good as the strongest.',
  },
  save: { name: 'Save money', can: 'A cheaper model that is still good enough for the work.' },
};

export const STATE_TEXT: Record<RequestState, string> = {
  succeeded: 'Answered',
  running: 'Running',
  failed: 'Failed',
  cancelled: 'Stopped early',
  unknown: 'Not known',
};

/** Why Heimdall used this model, in one sentence. Unknown reasons are left out. */
const REASONS: Record<string, string> = {
  best_value: 'It was the best value: good enough for this work, and the cheapest of those.',
  cheapest_good_enough: 'It was the cheapest model good enough for this work.',
  strongest: 'It was the strongest model for this work.',
  strongest_below_pass_mark: 'No model was clearly good at this work, so the strongest was used.',
  same_conversation: 'It was already answering this conversation, so nothing was lost.',
  tool_call_open: 'It was in the middle of using a tool, so it had to finish.',
  named_by_caller: 'Your program asked for this model by name.',
  backup: 'The first choice did not answer, so a backup did.',
  unavailable: 'The model used before was not available, so another took over.',
  high_risk: 'The work looked risky, so a stronger model took over.',
  task_changed: 'The kind of work changed, and this model suits the new work better.',
  cache_expired: 'After a long break, this model was better value for the conversation.',
  no_task_given: 'The kind of work was not known, so a safe all-round model was used.',
  unknown_task: 'The kind of work was not known, so a safe all-round model was used.',
  cheaper_for_this_task: 'It does the same work for less.',
};
export const reasonText = (reason: unknown): string | null =>
  typeof reason === 'string' ? (REASONS[reason] ?? null) : null;

const ERRORS: Record<string, string> = {
  BUDGET_EXCEEDED: 'The workspace had reached its spending limit.',
  KEY_LIMIT_EXCEEDED: 'The key had reached its spending limit.',
  PROVIDER_BUSY: 'The company running the model was too busy.',
  PROVIDER_FAILED: 'The company running the model did not answer properly.',
  PROVIDER_REFUSED: 'The company running the model refused the request.',
  PROVIDER_REJECTED: 'The model did not accept the request.',
  ABANDONED: 'The server stopped before this finished.',
  NOT_SENT: 'The server stopped before this was sent to a model.',
  CANCELLED: 'Your program stopped waiting.',
};
export const errorText = (code: string | null): string | null =>
  code ? (ERRORS[code] ?? `Something went wrong (${words(code).toLowerCase()}).`) : null;

const PERIOD = { day: 'a day', week: 'a week', month: 'a month' } as const;

/** `$1.20 of $5.00 a day`, or only what was spent when there is no limit. */
export function spending(key: Pick<Key, 'limit' | 'limit_period' | 'spent'>): string {
  if (key.limit === null) return `${dollars(key.spent)}, no limit`;
  const period = key.limit_period ? ` ${PERIOD[key.limit_period]}` : '';
  return `${dollars(key.spent)} of ${dollars(key.limit)}${period}`;
}

/** A price per million tokens. */
export function price(input: number, output: number): string {
  if (!input && !output) return 'Free';
  const show = (usd: number) =>
    usd < 0.1 ? `$${Number(usd.toFixed(3))}` : `$${usd.toFixed(2).replace('.00', '')}`;
  return `${show(input)} in, ${show(output)} out`;
}

export function eventText(event: KeyEvent): string {
  const { detail } = event;
  const what =
    event.what === 'changed' && 'paused' in detail
      ? detail['paused']
        ? 'paused'
        : 'restarted'
      : event.what;
  return `${event.by ?? 'Someone'} ${what} “${event.key}”`;
}

/** Saved model names in neither the public catalog nor the workspace's own list. */
export function goneFrom(
  saved: readonly string[],
  listed: readonly string[],
  own: readonly string[],
): string[] {
  // With no catalog to compare against, nothing can be called missing.
  if (listed.length === 0) return [];
  const known = new Set([...listed, ...own]);
  return saved.filter((each) => !known.has(each));
}

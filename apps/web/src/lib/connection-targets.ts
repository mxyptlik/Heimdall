import type { ConnectionTarget, ConnectionTargetChoice } from './workspace-api';

/** A target as one word, such as `provider:openai`, which a form can carry. */
export const targetKey = ({ kind, id }: ConnectionTarget) => `${kind}:${id}`;

export function targetFrom(key: string): ConnectionTarget {
  const at = key.indexOf(':');
  return { kind: key.slice(0, at) as ConnectionTarget['kind'], id: key.slice(at + 1) };
}

export function targetName(key: string, choices: readonly ConnectionTargetChoice[]): string {
  return choices.find((each) => targetKey(each) === key)?.name ?? targetFrom(key).id;
}

/** `Only OpenAI, OpenCode`, or what it is when nothing narrows it. */
export function connectionText(
  mode: string | undefined,
  targets: readonly ConnectionTarget[] | undefined,
  choices: readonly ConnectionTargetChoice[],
  any: string,
): string {
  if (!targets?.length) return any;
  const names = targets.map((each) => targetName(targetKey(each), choices)).join(', ');
  return `${mode === 'prefer' ? 'Prefer' : 'Only'} ${names}`;
}

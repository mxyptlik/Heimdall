export type ModelMode = 'auto' | 'only' | 'one' | 'set';

export interface ModelPolicy {
  readonly model_mode: ModelMode;
  readonly models: readonly string[];
  readonly pinned_model: string | null;
}

export type ProviderMode = 'auto' | 'prefer' | 'only';

export interface ConnectionPolicy {
  readonly provider_mode: ProviderMode;
  readonly allowed_providers: readonly string[];
  readonly allowed_connections: readonly string[];
  readonly preferred_connection: string | null;
  readonly sticky_connection: boolean;
}

export interface ModelTreeEntry {
  readonly id: string;
  readonly name: string;
  readonly maker: string;
  readonly family: string;
  readonly new?: boolean;
  readonly estimated?: boolean;
}

export interface ModelFamily {
  readonly id: string;
  readonly maker: string;
  readonly name: string;
  readonly models: readonly ModelTreeEntry[];
}

export interface ModelMaker {
  readonly id: string;
  readonly name: string;
  readonly families: readonly ModelFamily[];
}

export interface ProviderGroup {
  readonly id: string;
  readonly name: string;
  readonly description?: string;
}

export interface ConnectionProfile {
  readonly id: string;
  readonly provider: string;
  readonly kind: string;
  readonly label: string;
  readonly ending: string;
  readonly enabled: boolean;
  readonly auto_switch: boolean;
  readonly paid: boolean;
}

export interface ModelModeOption {
  readonly value: ModelMode;
  readonly name: string;
  readonly can: string;
}

export const MODEL_MODES: readonly ModelModeOption[] = [
  { value: 'auto', name: 'Auto', can: 'Any allowed model. Heimdall chooses what fits the work.' },
  {
    value: 'only',
    name: 'Only these models',
    can: 'Heimdall may use only the models you choose here.',
  },
  {
    value: 'one',
    name: 'Stick to one model',
    can: 'Every request uses one model you choose. It never switches to another.',
  },
  {
    value: 'set',
    name: 'Stick to this set',
    can: 'Heimdall stays inside the models you choose and never uses one outside the set.',
  },
];

export interface ProviderModeOption {
  readonly value: ProviderMode;
  readonly name: string;
  readonly can: string;
}

export const PROVIDER_MODES: readonly ProviderModeOption[] = [
  {
    value: 'auto',
    name: 'Let Heimdall choose',
    can: 'Any enabled connection may be used. Heimdall picks the best one for each request.',
  },
  {
    value: 'prefer',
    name: 'Prefer this connection',
    can: 'Try this connection first. Heimdall uses another enabled connection only if it cannot serve the request.',
  },
  {
    value: 'only',
    name: 'Only use these connections',
    can: 'Use only the connections you choose. Every other provider and connection stays out.',
  },
];

export const MODEL_ERRORS = {
  needModels: 'Choose at least one model, or use Auto.',
  needPinned: 'Choose one model to stick to.',
  pinnedGone: 'The model you chose is no longer available. Choose another model.',
} as const;

export const CONNECTION_ERRORS = {
  needPreference: 'Choose a connection to prefer, or let Heimdall choose.',
  needConnections: 'Choose at least one connection, or let Heimdall choose.',
} as const;

export const PAID_AUTO_SWITCH_WORDING =
  'When your plan runs out, Heimdall carries on with this account, and you pay for what it uses. You can turn this off here or later in Settings.';

export const STICKY_CONNECTION_HELP =
  'When on, a conversation stays on the connection it started on while that connection can still serve it. That keeps its saved context and can cost less. Turn it off to let Heimdall move a conversation between connections.';

export const READ_ONLY_NOTE = 'Only an owner or admin can change these settings.';

export const PAID_PREFERENCE_OFF =
  'The preferred connection is turned off. Heimdall will use another enabled connection when it can.';

export const DEFAULT_MODEL_POLICY: ModelPolicy = {
  model_mode: 'auto',
  models: [],
  pinned_model: null,
};

export const DEFAULT_CONNECTION_POLICY: ConnectionPolicy = {
  provider_mode: 'auto',
  allowed_providers: [],
  allowed_connections: [],
  preferred_connection: null,
  sticky_connection: true,
};

export const FIXTURE_MODELS: readonly ModelTreeEntry[] = [
  {
    id: 'anthropic/claude-sonnet-4',
    name: 'Claude Sonnet 4',
    maker: 'Anthropic',
    family: 'Claude 4',
  },
  {
    id: 'anthropic/claude-opus-4',
    name: 'Claude Opus 4',
    maker: 'Anthropic',
    family: 'Claude 4',
  },
  {
    id: 'anthropic/claude-3-7-sonnet',
    name: 'Claude 3.7 Sonnet',
    maker: 'Anthropic',
    family: 'Claude 3.7',
  },
  { id: 'openai/gpt-5', name: 'GPT-5', maker: 'OpenAI', family: 'GPT-5' },
  { id: 'openai/gpt-5-mini', name: 'GPT-5 mini', maker: 'OpenAI', family: 'GPT-5' },
  { id: 'openai/gpt-4.1', name: 'GPT-4.1', maker: 'OpenAI', family: 'GPT-4.1' },
  {
    id: 'google/gemini-2.5-pro',
    name: 'Gemini 2.5 Pro',
    maker: 'Google',
    family: 'Gemini 2.5',
  },
  {
    id: 'google/gemini-2.5-flash',
    name: 'Gemini 2.5 Flash',
    maker: 'Google',
    family: 'Gemini 2.5',
  },
];

export const FIXTURE_PROVIDERS: readonly ProviderGroup[] = [
  {
    id: 'opencode',
    name: 'OpenCode',
    description: 'OpenCode Go and OpenCode Zen',
  },
  {
    id: 'openrouter',
    name: 'OpenRouter',
    description: 'Pay as you go',
  },
  {
    id: 'openai',
    name: 'OpenAI',
    description: 'API key',
  },
];

export const FIXTURE_CONNECTIONS: readonly ConnectionProfile[] = [
  {
    id: 'conn_opencode_go',
    provider: 'opencode',
    kind: 'opencode-go',
    label: 'OpenCode Go',
    ending: '42a1',
    enabled: true,
    auto_switch: true,
    paid: false,
  },
  {
    id: 'conn_opencode_zen',
    provider: 'opencode',
    kind: 'opencode-zen',
    label: 'OpenCode Zen',
    ending: '9c04',
    enabled: true,
    auto_switch: true,
    paid: true,
  },
  {
    id: 'conn_openrouter',
    provider: 'openrouter',
    kind: 'openrouter',
    label: 'OpenRouter',
    ending: 'b81e',
    enabled: true,
    auto_switch: true,
    paid: true,
  },
  {
    id: 'conn_openai',
    provider: 'openai',
    kind: 'openai',
    label: 'OpenAI',
    ending: '7d2f',
    enabled: true,
    auto_switch: true,
    paid: true,
  },
];

export type CheckState = 'unchecked' | 'mixed' | 'checked';

export function slugify(text: string): string {
  const slug = text
    .trim()
    .toLowerCase()
    .replaceAll(/[^a-z0-9]+/g, '-')
    .replaceAll(/^-|-$/g, '');
  return slug || 'group';
}

export function buildModelTree(models: readonly ModelTreeEntry[]): readonly ModelMaker[] {
  const makers = new Map<
    string,
    {
      id: string;
      name: string;
      families: Map<string, { id: string; maker: string; name: string; models: ModelTreeEntry[] }>;
    }
  >();
  for (const model of models) {
    let maker = makers.get(model.maker);
    if (!maker) {
      const id = slugify(model.maker);
      maker = { id, name: model.maker, families: new Map() };
      makers.set(model.maker, maker);
    }
    let family = maker.families.get(model.family);
    if (!family) {
      family = {
        id: `${maker.id}::${slugify(model.family)}`,
        maker: maker.id,
        name: model.family,
        models: [],
      };
      maker.families.set(model.family, family);
    }
    family.models.push(model);
  }
  return [...makers.values()].map((maker) => ({
    id: maker.id,
    name: maker.name,
    families: [...maker.families.values()].map((family) => ({
      id: family.id,
      maker: family.maker,
      name: family.name,
      models: family.models,
    })),
  }));
}

export function checkState(ids: readonly string[], selected: readonly string[]): CheckState {
  if (ids.length === 0) return 'unchecked';
  const chosen = ids.filter((id) => selected.includes(id)).length;
  if (chosen === 0) return 'unchecked';
  if (chosen === ids.length) return 'checked';
  return 'mixed';
}

export function validateModelPolicy(
  policy: ModelPolicy,
  models?: readonly ModelTreeEntry[],
): readonly string[] {
  const errors: string[] = [];
  if ((policy.model_mode === 'only' || policy.model_mode === 'set') && policy.models.length === 0) {
    errors.push(MODEL_ERRORS.needModels);
  }
  if (policy.model_mode === 'one') {
    if (!policy.pinned_model) {
      errors.push(MODEL_ERRORS.needPinned);
    } else if (models && !models.some((model) => model.id === policy.pinned_model)) {
      errors.push(MODEL_ERRORS.pinnedGone);
    }
  }
  return errors;
}

export function validateConnectionPolicy(
  policy: ConnectionPolicy,
  connections: readonly ConnectionProfile[],
): readonly string[] {
  const errors: string[] = [];
  if (policy.provider_mode === 'prefer') {
    const preferred = connections.find(
      (connection) => connection.id === policy.preferred_connection,
    );
    if (!preferred) errors.push(CONNECTION_ERRORS.needPreference);
  }
  if (policy.provider_mode === 'only') {
    const effective = effectiveAllowedConnections(policy, connections);
    if (effective.length === 0) errors.push(CONNECTION_ERRORS.needConnections);
  }
  return errors;
}

export function effectiveAllowedConnections(
  policy: Pick<ConnectionPolicy, 'allowed_providers' | 'allowed_connections'>,
  connections: readonly ConnectionProfile[],
): readonly string[] {
  return connections
    .filter(
      (connection) =>
        policy.allowed_providers.includes(connection.provider) ||
        policy.allowed_connections.includes(connection.id),
    )
    .map((connection) => connection.id);
}

export function providerIdsForSelection(
  providers: readonly ProviderGroup[],
  connections: readonly ConnectionProfile[],
  selected: readonly string[],
): readonly string[] {
  return providers
    .filter((provider) => {
      const ids = connections
        .filter((connection) => connection.provider === provider.id)
        .map((connection) => connection.id);
      return ids.length > 0 && ids.every((id) => selected.includes(id));
    })
    .map((provider) => provider.id);
}

export function summarizeModelPolicy(
  policy: ModelPolicy,
  models: readonly ModelTreeEntry[],
): string {
  const nameOf = (id: string) => models.find((model) => model.id === id)?.name ?? id;
  if (policy.model_mode === 'auto') return 'Auto: any allowed model may be used.';
  if (policy.model_mode === 'one') {
    if (!policy.pinned_model) return 'No model chosen yet.';
    const pinned = models.find((model) => model.id === policy.pinned_model);
    return pinned ? `Stuck to ${pinned.name}.` : `Stuck to ${policy.pinned_model}.`;
  }
  const names = policy.models.map(nameOf);
  const label = policy.model_mode === 'only' ? 'Only these models' : 'Stick to this set';
  if (names.length === 0) return `${label}: none chosen yet.`;
  return `${label} (${names.length}): ${names.join(', ')}.`;
}

export function summarizeConnectionPolicy(
  policy: ConnectionPolicy,
  connections: readonly ConnectionProfile[],
): string {
  const labelOf = (id: string) => connections.find((each) => each.id === id)?.label ?? id;
  if (policy.provider_mode === 'prefer') {
    if (!policy.preferred_connection) return 'Prefer this connection: none chosen yet.';
    const preferred = connections.find((each) => each.id === policy.preferred_connection);
    return `Prefer ${labelOf(policy.preferred_connection)}${
      preferred && !preferred.enabled ? ' (turned off)' : ''
    }; other enabled connections may be used if it cannot serve the request.`;
  }
  if (policy.provider_mode === 'only') {
    const ids = effectiveAllowedConnections(policy, connections);
    const names = ids.map(labelOf);
    if (names.length === 0) return 'Only use these connections: none chosen yet.';
    const providers = policy.allowed_providers.length
      ? ` (providers: ${policy.allowed_providers.join(', ')})`
      : '';
    return `Only use these connections (${names.length}): ${names.join(', ')}${providers}.`;
  }
  return 'Let Heimdall choose any enabled connection.';
}

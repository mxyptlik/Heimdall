'use client';

import { useId, useState } from 'react';
import { addConnection, changeConnection, removeConnection } from '@/lib/workspace-actions';
import type {
  ConnectionProvider,
  ConnectionWithUsage,
  ModelListState,
  PlanUsageSnapshot,
  PlanUsageWindow,
} from '@/lib/workspace-api';
import { dollars } from '@/lib/workspace-words';
import { ConnectionModels, MoveButtons, useConnectionOrder } from './connection-routing-controls';
import { ActionButton, FormDialog } from './form-dialog';
import { LocalTime } from './local-time';

export const AUTO_SWITCH_TEXT =
  'When your plan runs out, Heimdall carries on with this account, and you pay for what it uses. You can turn this off here or later in Settings.';

const PAID_BY_TEXT: Record<ConnectionProvider['paid_by'], string> = {
  plan: 'Plan',
  use: 'Pay-as-you-go',
};

const STATE_TEXT: Record<string, string> = {
  ok: 'Available',
  limited: 'Limited',
  exhausted: 'Used up',
  unknown: 'unknown',
};

const LIST_FAILURE_TEXT: Record<NonNullable<ModelListState['error']>, string> = {
  key_refused: 'the provider refused the key',
  unreachable: 'the provider could not be reached',
  bad_reply: 'the reply could not be read',
  too_large: 'the list was too large',
  key_unreadable: 'the saved key could not be read',
};

function ModelListLine({ state }: { state: ModelListState }) {
  return (
    <span className="block text-sm">
      Model list:{' '}
      {state.last_read ? (
        <>
          {state.out_of_date ? 'out of date, ' : ''}last read <LocalTime at={state.last_read} />
        </>
      ) : (
        'not read yet'
      )}
      .{state.error ? ` The last try failed: ${LIST_FAILURE_TEXT[state.error]}.` : ''}
    </span>
  );
}

function numberText(value: string | number): string {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? String(parsed) : String(value);
}

function windowText(window: PlanUsageWindow): string {
  const name = window.name.replaceAll('_', ' ');
  if (window.percent != null) {
    const left = window.unit === 'percent' && window.remaining != null;
    const rest = left ? `, ${numberText(window.remaining as string)}% left` : '';
    return `${name} ${numberText(window.percent)}% used${rest}`;
  }
  if (window.unit === 'usd' && window.used != null && window.limit != null) {
    return `${name} ${dollars(window.used)} of ${dollars(window.limit)} used`;
  }
  if (window.used != null && window.limit != null) {
    return `${name} ${window.used} of ${window.limit} used`;
  }
  if (window.remaining != null) return `${name} ${window.remaining} left`;
  return `${name} ${window.status ?? 'unknown'}`;
}

/** What the latest plan snapshot says, or `unknown` when there is none or the provider has no source. */
export function planUsageText(connection: ConnectionWithUsage): string {
  if (connection.supported === false || !connection.usage) return 'unknown';
  const usage: PlanUsageSnapshot = connection.usage;
  if (usage.state === 'unknown') return 'unknown';
  const state = STATE_TEXT[usage.state] ?? usage.state;
  const windows = (usage.windows ?? []).map(windowText);
  return [state, ...windows].join(' · ');
}

/** The next renewal time the server reported, or null when it is unknown. Never guessed. */
export function renewalOf(connection: ConnectionWithUsage): string | null {
  if (connection.supported === false || !connection.usage) return null;
  const usage = connection.usage;
  const window = usage.windows?.find((each) => each.renews_at ?? each.resets_at);
  return usage.renews_at ?? usage.resets_at ?? window?.renews_at ?? window?.resets_at ?? null;
}

function AutoSwitchFields({ initial }: { initial: boolean }) {
  const id = useId();
  const [chosen, setChosen] = useState(initial);
  return (
    <div className="grid gap-2">
      <label className="flex items-start gap-3" htmlFor={id}>
        <input
          id={id}
          type="checkbox"
          className="mt-1.5 shrink-0"
          aria-describedby={`${id}-note`}
          checked={chosen}
          onChange={(event) => setChosen(event.target.checked)}
        />
        <span className="font-semibold">Carry on with this account when the plan runs out</span>
      </label>
      <p id={`${id}-note`} className="hd-hint">
        {AUTO_SWITCH_TEXT}
      </p>
      <input type="hidden" name="auto_switch" value={chosen ? 'true' : 'false'} />
    </div>
  );
}

function RenameFields({ label }: { label: string }) {
  const id = useId();
  return (
    <div className="hd-field">
      <label htmlFor={id}>Name</label>
      <input
        id={id}
        name="label"
        required
        maxLength={100}
        autoComplete="off"
        defaultValue={label}
      />
    </div>
  );
}

function AddConnection({
  workspace,
  providers,
  connected,
}: {
  workspace: string;
  providers: readonly ConnectionProvider[];
  connected: readonly string[];
}) {
  return (
    <FormDialog
      trigger="Connect an account"
      look="main"
      title="Connect an account"
      action={addConnection}
      fields={{ workspace }}
      submit="Connect"
    >
      <AddConnectionFields providers={providers} connected={connected} />
    </FormDialog>
  );
}

function AddConnectionFields({
  providers,
  connected,
}: {
  providers: readonly ConnectionProvider[];
  connected: readonly string[];
}) {
  const id = useId();
  const [provider, setProvider] = useState(
    () => providers.find((each) => !connected.includes(each.id))?.id ?? providers[0]?.id ?? '',
  );
  const chosen = providers.find((each) => each.id === provider);
  const paid = chosen?.paid_by === 'use';
  const allConnected =
    providers.length > 0 && providers.every((each) => connected.includes(each.id));
  return (
    <>
      {providers.length === 0 ? (
        <p role="alert" className="hd-error">
          No provider accounts can be connected on this server.
        </p>
      ) : null}
      {allConnected ? (
        <p className="hd-notice">
          Every provider is already connected. Remove one to connect a different key.
        </p>
      ) : null}
      <div className="hd-field">
        <label htmlFor={`${id}-provider`}>Provider</label>
        <select
          id={`${id}-provider`}
          name="provider"
          required
          value={provider}
          onChange={(event) => setProvider(event.target.value)}
        >
          {providers.map((each) => (
            <option key={each.id} value={each.id} disabled={connected.includes(each.id)}>
              {each.name}
            </option>
          ))}
        </select>
        {chosen ? <small>{chosen.description}</small> : null}
      </div>
      <div className="hd-field">
        <label htmlFor={`${id}-label`}>Name (optional)</label>
        <input
          id={`${id}-label`}
          name="label"
          maxLength={100}
          autoComplete="off"
          placeholder="For example, Work account"
        />
      </div>
      <div className="hd-field">
        <label htmlFor={`${id}-key`}>API key</label>
        <input
          id={`${id}-key`}
          name="api_key"
          type="password"
          required
          minLength={8}
          maxLength={1000}
          autoComplete="off"
          spellCheck={false}
          aria-describedby={`${id}-key-note`}
        />
        <small id={`${id}-key-note`}>It is encrypted when saved and never shown again.</small>
      </div>
      {paid ? (
        <AutoSwitchFields initial />
      ) : (
        <input type="hidden" name="auto_switch" value="true" />
      )}
    </>
  );
}

function ConnectionActions({
  workspace,
  connection,
}: {
  workspace: string;
  connection: ConnectionWithUsage;
}) {
  const fields = { workspace, connection: connection.id };
  return (
    <span className="flex flex-wrap items-start gap-3">
      <FormDialog
        trigger="Rename"
        title={`Rename “${connection.label}”`}
        action={changeConnection}
        fields={fields}
        submit="Save"
      >
        <RenameFields label={connection.label} />
      </FormDialog>
      <ActionButton
        action={changeConnection}
        fields={{ ...fields, enabled: String(!connection.enabled) }}
      >
        {connection.enabled ? 'Turn off' : 'Turn on'}
      </ActionButton>
      {connection.paid_by === 'use' ? (
        <FormDialog
          trigger="Auto-switch"
          title={`Auto-switch for “${connection.label}”`}
          action={changeConnection}
          fields={fields}
          submit="Save"
        >
          <AutoSwitchFields initial={connection.auto_switch} />
        </FormDialog>
      ) : null}
      <FormDialog
        trigger="Delete"
        look="danger"
        danger
        title={`Delete “${connection.label}”?`}
        action={removeConnection}
        fields={fields}
        submit="Delete connection"
      >
        <p>
          Heimdall stops using this account at once. You can connect the provider again later. This
          cannot be undone.
        </p>
      </FormDialog>
      <ConnectionModels workspace={workspace} connection={connection} />
    </span>
  );
}

/** The provider accounts connected to one workspace, and the controls for managing them. */
export function Connections({
  workspace,
  connections,
  providers,
  available,
  canManage,
}: {
  workspace: string;
  connections: readonly ConnectionWithUsage[];
  providers: readonly ConnectionProvider[];
  available: boolean;
  canManage: boolean;
}) {
  const connected = connections.map((each) => each.provider);
  const order = useConnectionOrder(
    workspace,
    connections.map((each) => each.id),
  );
  return (
    <>
      {available ? null : (
        <p role="status" className="hd-notice">
          Connecting provider accounts is not set up on this server.
        </p>
      )}
      {canManage ? (
        available ? (
          <div className="flex flex-wrap items-center justify-end gap-3">
            <AddConnection workspace={workspace} providers={providers} connected={connected} />
          </div>
        ) : null
      ) : (
        <p className="hd-hint">
          Only an owner or admin of this workspace can connect, change, or remove provider accounts.
        </p>
      )}
      {canManage && connections.length > 1 ? (
        <p className="hd-hint">
          When two connections would serve equally well, the one higher in the list is used.
        </p>
      ) : null}
      {order.pending ? (
        <p role="status" className="hd-hint">
          Saving the order…
        </p>
      ) : null}
      {order.error ? (
        <p role="alert" className="hd-error">
          {order.error}
        </p>
      ) : null}
      {connections.length === 0 ? (
        <div className="hd-panel grid gap-2">
          <h2>No connections yet</h2>
          <p>
            {!available
              ? 'No provider accounts are connected.'
              : canManage
                ? 'Use Connect an account to add a provider account this workspace can use.'
                : 'An owner or admin can connect a provider account this workspace can use.'}
          </p>
        </div>
      ) : (
        <ul className="hd-rows" aria-label="Connections">
          {connections.map((connection, at) => {
            const renewal = renewalOf(connection);
            return (
              <li key={connection.id} className="hd-row">
                <span className="min-w-0 flex-1 basis-56">
                  <span className="flex flex-wrap items-center gap-2">
                    <strong>{connection.provider_name}</strong>
                    <span
                      className={`hd-badge ${connection.paid_by === 'plan' ? 'hd-badge--good' : ''}`}
                    >
                      {PAID_BY_TEXT[connection.paid_by]}
                    </span>
                    <span
                      className={`hd-badge ${connection.enabled ? 'hd-badge--good' : 'hd-badge--warn'}`}
                    >
                      {connection.enabled ? 'Enabled' : 'Disabled'}
                    </span>
                  </span>
                  <span className="block">{connection.label}</span>
                  <span className="hd-hint block">••••{connection.ending}</span>
                  <span className="hd-hint block">{connection.description}</span>
                  <span className="block text-sm">
                    <span>Plan usage: {planUsageText(connection)}</span>
                    {planUsageText(connection) !== 'unknown' && connection.usage?.observed_at ? (
                      <span className="hd-hint">
                        {' '}
                        as of <LocalTime at={connection.usage.observed_at} />
                      </span>
                    ) : null}
                  </span>
                  {connection.usage?.ran_out_at ? (
                    <span className="block text-sm">
                      Ran out: seen used up since <LocalTime at={connection.usage.ran_out_at} />
                    </span>
                  ) : null}
                  {connection.model_list ? <ModelListLine state={connection.model_list} /> : null}
                  {connection.not_offered?.map((each) => (
                    <span key={each.model} className="block text-sm">
                      Not offered: {each.model}. The provider refused it for this key. Heimdall will
                      try it again after <LocalTime at={each.retry_at} />.
                    </span>
                  ))}
                  {connection.models_off?.length ? (
                    <span className="block text-sm">
                      Turned off: {connection.models_off.join(', ')}
                    </span>
                  ) : null}
                  <span className="hd-hint block">
                    Renews: {renewal ? <LocalTime at={renewal} /> : 'unknown'}
                  </span>
                  {connection.paid_by === 'use' ? (
                    <span className="hd-hint block">
                      Auto-switch: {connection.auto_switch ? 'On' : 'Off'}
                    </span>
                  ) : null}
                </span>
                {canManage && connections.length > 1 ? (
                  <MoveButtons
                    label={connection.label}
                    at={at}
                    count={connections.length}
                    pending={order.pending}
                    move={order.move}
                  />
                ) : null}
                {canManage ? (
                  <ConnectionActions workspace={workspace} connection={connection} />
                ) : null}
              </li>
            );
          })}
        </ul>
      )}
    </>
  );
}

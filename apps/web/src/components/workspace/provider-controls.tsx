'use client';

import { useId, useState } from 'react';
import type { ConnectionPolicy, ConnectionProfile, ProviderGroup } from '@/lib/connection-controls';
import {
  DEFAULT_CONNECTION_POLICY,
  PAID_AUTO_SWITCH_WORDING,
  PAID_PREFERENCE_OFF,
  PROVIDER_MODES,
  READ_ONLY_NOTE,
  STICKY_CONNECTION_HELP,
  checkState,
  effectiveAllowedConnections,
  providerIdsForSelection,
  summarizeConnectionPolicy,
  validateConnectionPolicy,
} from '@/lib/connection-controls';
import { TriCheckbox } from './tri-checkbox';

export interface ProviderControlsProps {
  providers: readonly ProviderGroup[];
  connections: readonly ConnectionProfile[];
  value?: ConnectionPolicy;
  defaultValue?: ConnectionPolicy;
  onChange?: (policy: ConnectionPolicy) => void;
  connectionValue?: readonly ConnectionProfile[];
  onConnectionsChange?: (connections: readonly ConnectionProfile[]) => void;
  readOnly?: boolean;
  disabled?: boolean;
}

export function ProviderControls({
  providers,
  connections,
  value,
  defaultValue,
  onChange,
  connectionValue,
  onConnectionsChange,
  readOnly = false,
  disabled = false,
}: ProviderControlsProps) {
  const id = useId();
  const [innerPolicy, setInnerPolicy] = useState<ConnectionPolicy>(
    () => defaultValue ?? DEFAULT_CONNECTION_POLICY,
  );
  const [innerConnections, setInnerConnections] = useState<readonly ConnectionProfile[]>(
    () => connections,
  );
  const policy = value ?? innerPolicy;
  const shownConnections = connectionValue ?? innerConnections;
  const locked = readOnly || disabled;
  const effective = effectiveAllowedConnections(policy, shownConnections);
  const errors = validateConnectionPolicy(policy, shownConnections);
  const preferred = shownConnections.find(
    (connection) => connection.id === policy.preferred_connection,
  );
  const preferenceOff =
    policy.provider_mode === 'prefer' && preferred !== undefined && !preferred.enabled;

  function changePolicy(next: ConnectionPolicy) {
    if (locked) return;
    if (value === undefined) setInnerPolicy(next);
    onChange?.(next);
  }

  function changeConnections(next: readonly ConnectionProfile[]) {
    if (locked) return;
    if (connectionValue === undefined) setInnerConnections(next);
    onConnectionsChange?.(next);
  }

  function changeConnection(
    connectionId: string,
    patch: Partial<Pick<ConnectionProfile, 'enabled' | 'auto_switch'>>,
  ) {
    changeConnections(
      shownConnections.map((connection) =>
        connection.id === connectionId ? { ...connection, ...patch } : connection,
      ),
    );
  }

  function setAllowed(nextIds: readonly string[]) {
    const ordered = shownConnections
      .filter((connection) => nextIds.includes(connection.id))
      .map((connection) => connection.id);
    changePolicy({
      ...policy,
      allowed_connections: ordered,
      allowed_providers: providerIdsForSelection(providers, shownConnections, ordered),
    });
  }

  function toggleAllowed(connectionId: string, on: boolean) {
    const next = new Set(effective);
    if (on) next.add(connectionId);
    else next.delete(connectionId);
    setAllowed([...next]);
  }

  function toggleProvider(providerId: string, on: boolean) {
    const next = new Set(effective);
    for (const connection of shownConnections) {
      if (connection.provider !== providerId) continue;
      if (on) next.add(connection.id);
      else next.delete(connection.id);
    }
    setAllowed([...next]);
  }

  return (
    <section className="grid gap-4" aria-labelledby={`${id}-title`}>
      <h2 id={`${id}-title`}>Providers and connections</h2>
      {readOnly ? <p className="hd-hint">{READ_ONLY_NOTE}</p> : null}
      <fieldset className="hd-set">
        <legend>Where may Heimdall run models?</legend>
        <div className="hd-cards">
          {PROVIDER_MODES.map((option) => (
            <label key={option.value} className="hd-card" htmlFor={`${id}-mode-${option.value}`}>
              <input
                id={`${id}-mode-${option.value}`}
                type="radio"
                name={`${id}-provider-mode`}
                value={option.value}
                aria-label={option.name}
                aria-describedby={`${id}-mode-${option.value}-can`}
                checked={policy.provider_mode === option.value}
                disabled={locked}
                onChange={() => changePolicy({ ...policy, provider_mode: option.value })}
                className="mt-1.5 shrink-0"
              />
              <span>
                <strong>{option.name}</strong>
                <small id={`${id}-mode-${option.value}-can`}>{option.can}</small>
              </span>
            </label>
          ))}
        </div>
      </fieldset>

      <p role="status" className="hd-hint">
        {summarizeConnectionPolicy(policy, shownConnections)}
      </p>

      {errors.length > 0 ? (
        <div className="grid gap-1">
          {errors.map((error) => (
            <p key={error} role="alert" className="hd-error">
              {error}
            </p>
          ))}
        </div>
      ) : null}

      {policy.provider_mode === 'prefer' ? (
        <div className="hd-field">
          <label htmlFor={`${id}-prefer`}>Connection to prefer</label>
          <select
            id={`${id}-prefer`}
            value={policy.preferred_connection ?? ''}
            disabled={locked}
            onChange={(event) =>
              changePolicy({ ...policy, preferred_connection: event.target.value || null })
            }
          >
            <option value="">Choose a connection</option>
            {providers.map((provider) => {
              const group = shownConnections.filter(
                (connection) => connection.provider === provider.id,
              );
              if (group.length === 0) return null;
              return (
                <optgroup key={provider.id} label={provider.name}>
                  {group.map((connection) => (
                    <option key={connection.id} value={connection.id}>
                      {connection.label}
                      {connection.enabled ? '' : ' (turned off)'}
                    </option>
                  ))}
                </optgroup>
              );
            })}
          </select>
          <small>
            Heimdall tries this connection first. If it cannot serve the request, another enabled
            and allowed connection may be used.
          </small>
          {preferenceOff ? (
            <p role="status" className="hd-notice">
              {PAID_PREFERENCE_OFF}
            </p>
          ) : null}
        </div>
      ) : null}

      {policy.provider_mode === 'only' ? (
        <p className="hd-hint">
          Choose a provider to allow all of its connections, or choose single connections below.
          Selecting OpenCode allows OpenCode Go and OpenCode Zen.
        </p>
      ) : null}

      {providers.length === 0 ? (
        <p className="hd-hint">No providers are connected yet. Connect an account to use models.</p>
      ) : (
        <div className="grid gap-4">
          {providers.map((provider) => {
            const group = shownConnections.filter(
              (connection) => connection.provider === provider.id,
            );
            const groupIds = group.map((connection) => connection.id);
            return (
              <section
                key={provider.id}
                aria-label={`${provider.name} connections`}
                className="grid gap-2 rounded-md border border-border bg-surface p-4"
              >
                <div className="grid gap-1">
                  {policy.provider_mode === 'only' && group.length > 0 ? (
                    <TriCheckbox
                      id={`${id}-provider-${provider.id}`}
                      label={<strong>{provider.name}</strong>}
                      ariaLabel={`${provider.name} provider`}
                      state={checkState(groupIds, effective)}
                      disabled={locked}
                      onChange={(on) => toggleProvider(provider.id, on)}
                    />
                  ) : (
                    <h3 className="m-0 text-base font-semibold">{provider.name}</h3>
                  )}
                  {provider.description ? <p className="hd-hint">{provider.description}</p> : null}
                </div>
                {group.length === 0 ? (
                  <p className="hd-hint">No connections under this provider yet.</p>
                ) : (
                  <ul className="m-0 grid list-none divide-y divide-border p-0">
                    {group.map((connection) => (
                      <li key={connection.id} className="grid gap-2 py-3">
                        <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                          {policy.provider_mode === 'only' ? (
                            <label
                              htmlFor={`${id}-allow-${connection.id}`}
                              className="flex cursor-pointer items-center gap-2"
                            >
                              <input
                                id={`${id}-allow-${connection.id}`}
                                type="checkbox"
                                checked={effective.includes(connection.id)}
                                disabled={locked}
                                onChange={(event) =>
                                  toggleAllowed(connection.id, event.target.checked)
                                }
                              />
                              <strong>{connection.label}</strong>
                            </label>
                          ) : (
                            <strong>{connection.label}</strong>
                          )}
                          {connection.ending ? (
                            <span className="font-mono text-xs text-muted">
                              ending {connection.ending}
                            </span>
                          ) : null}
                          <span
                            className={connection.paid ? 'hd-badge hd-badge--warn' : 'hd-badge'}
                          >
                            {connection.paid ? 'Paid' : 'Plan'}
                          </span>
                          {!connection.enabled ? (
                            <span className="hd-badge hd-badge--bad">Turned off</span>
                          ) : null}
                        </div>
                        <div className="flex flex-wrap items-center gap-x-5 gap-y-2">
                          <label
                            className="flex cursor-pointer items-center gap-2 text-sm"
                            htmlFor={`${id}-enabled-${connection.id}`}
                          >
                            <input
                              id={`${id}-enabled-${connection.id}`}
                              type="checkbox"
                              aria-label={`Enable ${connection.label}`}
                              checked={connection.enabled}
                              disabled={locked}
                              onChange={(event) =>
                                changeConnection(connection.id, {
                                  enabled: event.target.checked,
                                })
                              }
                            />
                            <span>Enabled</span>
                          </label>
                        </div>
                        {connection.paid ? (
                          <div className="grid gap-1">
                            <label
                              className="flex cursor-pointer items-start gap-2 text-sm"
                              htmlFor={`${id}-auto-${connection.id}`}
                            >
                              <input
                                id={`${id}-auto-${connection.id}`}
                                type="checkbox"
                                aria-label={`Auto-switch for ${connection.label}`}
                                checked={connection.auto_switch}
                                disabled={locked}
                                onChange={(event) =>
                                  changeConnection(connection.id, {
                                    auto_switch: event.target.checked,
                                  })
                                }
                                className="mt-1 shrink-0"
                              />
                              <span>Carry on with this paid account when a plan runs out</span>
                            </label>
                            <p className="hd-hint">{PAID_AUTO_SWITCH_WORDING}</p>
                          </div>
                        ) : null}
                      </li>
                    ))}
                  </ul>
                )}
              </section>
            );
          })}
        </div>
      )}

      <fieldset className="hd-set">
        <legend>Conversations</legend>
        <label className="hd-card" htmlFor={`${id}-sticky`}>
          <input
            id={`${id}-sticky`}
            type="checkbox"
            aria-label="Keep each conversation on one connection"
            checked={policy.sticky_connection}
            disabled={locked}
            onChange={(event) =>
              changePolicy({ ...policy, sticky_connection: event.target.checked })
            }
            className="mt-1.5 shrink-0"
          />
          <span>
            <strong>Keep each conversation on one connection</strong>
            <small>{STICKY_CONNECTION_HELP}</small>
          </span>
        </label>
      </fieldset>
    </section>
  );
}

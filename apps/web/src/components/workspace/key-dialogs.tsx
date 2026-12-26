'use client';

import { useState } from 'react';
import { targetKey } from '@/lib/connection-targets';
import type { ConnectionTargetChoice, Key } from '@/lib/workspace-api';
import { changeKey, createKey, replaceKey, revokeKey } from '@/lib/workspace-actions';
import { ACCESS_TEXT } from '@/lib/workspace-words';
import { AmountChoice, RadioCards } from './choices';
import { Connect } from './connect';
import { FormDialog } from './form-dialog';
import { ModelPicker } from './model-list';
import { TargetPicker } from './target-picker';

/** `5.000000000` as `5`, so it matches the amounts on offer. */
const plain = (amount: string | null | undefined) => (amount ? String(Number(amount)) : '');

function KeyFields({
  workspace,
  current,
  gone = [],
  targets,
}: {
  targets?: readonly ConnectionTargetChoice[] | undefined;
  workspace: string;
  current?: Key;
  gone?: readonly string[] | undefined;
}) {
  const [scope, setScope] = useState(current?.models.length ? 'some' : 'any');
  const before = (current?.connection_targets ?? []).map(targetKey);
  const [connections, setConnections] = useState(before.length ? 'some' : 'any');
  const soon = current?.expires_at ? current.expires_at.slice(0, 10) : 'never';
  return (
    <>
      <div className="hd-field">
        <label htmlFor="key-name">Name</label>
        <input
          id="key-name"
          name="name"
          required
          maxLength={100}
          autoComplete="off"
          placeholder="For example, My coding agent"
          defaultValue={current?.name}
        />
      </div>
      <AmountChoice
        name="limit"
        legend="Most it may spend"
        none="No limit"
        amounts={['5', '20', '100']}
        show={(amount) => `$${amount}`}
        initial={current ? plain(current.limit) : '5'}
        min={0}
        max={1000000}
        step="any"
        unit="Amount in dollars"
      >
        <div className="hd-field mt-3">
          <label htmlFor="key-period">How often the limit starts again</label>
          <select
            id="key-period"
            name="period"
            defaultValue={current ? (current.limit_period ?? '') : 'month'}
          >
            <option value="day">Every day</option>
            <option value="week">Every Monday</option>
            <option value="month">Every month</option>
            <option value="">Never: it stops for good</option>
          </select>
        </div>
      </AmountChoice>
      <div className="hd-field">
        <label htmlFor="key-days">Stops working after</label>
        <select id="key-days" name="days" defaultValue={current ? 'keep' : '90'}>
          {current ? <option value="keep">No change ({soon})</option> : null}
          <option value="7">7 days from now</option>
          <option value="30">30 days from now</option>
          <option value="90">90 days from now</option>
          <option value="365">1 year from now</option>
          <option value="">Never</option>
        </select>
      </div>
      {current ? null : (
        <RadioCards
          name="access"
          legend="What it is for"
          initial="call"
          options={Object.entries(ACCESS_TEXT).map(([value, text]) => ({ value, ...text }))}
        />
      )}
      <details className="hd-more" open={Boolean(current?.models.length || before.length)}>
        <summary>More limits</summary>
        <div className="grid gap-5 pt-4">
          <AmountChoice
            name="per_minute"
            legend="Most requests a minute"
            none="Same as the workspace"
            amounts={['10', '60', '300']}
            show={(amount) => amount}
            initial={plain(current?.requests_per_minute?.toString())}
            min={1}
            max={100000}
            step="1"
            unit="Requests a minute"
          />
          <RadioCards
            name="scope"
            legend="Models it may use"
            initial={scope}
            onPick={setScope}
            options={[
              { value: 'any', name: 'Any model this workspace allows' },
              { value: 'some', name: 'Only models I choose' },
            ]}
          />
          {scope === 'some' ? (
            <ModelPicker
              name="models"
              label="Chosen models"
              initial={current?.models ?? []}
              workspace={workspace}
              gone={gone}
              goneText="Not available now"
            />
          ) : null}
          {targets ? (
            <>
              <input type="hidden" name="targets_before" value={before.join('\n')} />
              <RadioCards
                name="connection_scope"
                legend="Connections it may use"
                initial={connections}
                onPick={setConnections}
                options={[
                  { value: 'any', name: 'Any connection this workspace allows' },
                  { value: 'some', name: 'Only connections I choose' },
                ]}
              />
              {connections === 'some' ? (
                <TargetPicker legend="Chosen connections" choices={targets} initial={before} />
              ) : null}
            </>
          ) : null}
        </div>
      </details>
    </>
  );
}

export function CreateKey({
  workspace,
  address,
  targets,
}: {
  workspace: string;
  address: string | null;
  targets?: readonly ConnectionTargetChoice[] | undefined;
}) {
  return (
    <FormDialog
      trigger="Create key"
      look="main"
      title="Create an API key"
      action={createKey}
      fields={{ workspace }}
      submit="Create key"
      after={(secret) => (
        <details className="hd-more">
          <summary>Connect your agent with it</summary>
          <div className="pt-4">
            <Connect address={address} secret={secret} />
          </div>
        </details>
      )}
    >
      <KeyFields workspace={workspace} targets={targets} />
    </FormDialog>
  );
}

export function KeyActions({
  workspace,
  current,
  gone,
  targets,
}: {
  targets?: readonly ConnectionTargetChoice[] | undefined;
  workspace: string;
  current: Key;
  /** Models this key names that are not in the lists right now. */
  gone?: readonly string[];
}) {
  const fields = { workspace, key: current.id };
  return (
    <>
      <FormDialog
        trigger="Edit"
        title={`Edit “${current.name}”`}
        action={changeKey}
        fields={fields}
        submit="Save"
      >
        <KeyFields workspace={workspace} current={current} gone={gone} targets={targets} />
        <p className="hd-hint">
          What a key is for cannot be changed. If you need something else, make a new key.
        </p>
      </FormDialog>
      <FormDialog
        trigger="Replace"
        title={`Replace “${current.name}”`}
        action={replaceKey}
        fields={fields}
        submit="Make a new key"
      >
        <p>You get a new key with the same limits. It works for 90 days.</p>
        <RadioCards
          name="grace"
          legend="What happens to the old key?"
          initial="24"
          options={[
            { value: '24', name: 'It works for one more day', can: 'Time to put the new one in.' },
            { value: '168', name: 'It works for one more week' },
            { value: '0', name: 'It stops now', can: 'Choose this if someone else may have it.' },
          ]}
        />
      </FormDialog>
      <FormDialog
        trigger="Delete"
        look="danger"
        danger
        title={`Delete “${current.name}”?`}
        action={revokeKey}
        fields={fields}
        submit="Delete key"
      >
        <p>Every program using it stops working at once. This cannot be undone.</p>
      </FormDialog>
    </>
  );
}

'use client';

import { useState } from 'react';
import { targetKey } from '@/lib/connection-targets';
import type { ConnectionTargetChoice, Routing } from '@/lib/workspace-api';
import { setRouting } from '@/lib/workspace-actions';
import { SETTING_TEXT } from '@/lib/workspace-words';
import { RadioCards } from './choices';
import { useSend } from './form-dialog';
import { ModelPicker } from './model-list';
import { FormState, useFormState } from './save-hold';
import { TargetPicker } from './target-picker';
import { useToast } from './toast';

/** Everything a workspace chooses about models, saved together. */
export function RoutingForm({
  workspace,
  saved,
  targets,
}: {
  workspace: string;
  saved: Routing;
  /** What connections can be chosen. Without it they are not shown, and are kept as saved. */
  targets?: readonly ConnectionTargetChoice[] | undefined;
}) {
  const [scope, setScope] = useState(
    saved.pinned_model ? 'one' : saved.models.length ? 'some' : 'any',
  );
  const [mode, setMode] = useState<string>(saved.connection_mode ?? 'any');
  const before = (saved.connection_targets ?? []).map(targetKey);
  const unknown = targets
    ? (saved.connection_targets ?? []).filter(
        (each) => !targets.some((choice) => targetKey(choice) === targetKey(each)),
      )
    : [];
  // An "only" list that names nothing known allows no connection at all.
  const stopped =
    saved.connection_mode === 'only' && unknown.length === (saved.connection_targets ?? []).length;
  const toast = useToast();
  const fields = {
    workspace,
    version: saved.version,
    had_pin: saved.pinned_model ? 'true' : null,
  };
  const { held, state } = useFormState();
  const { send, pending, error } = useSend(setRouting, fields, (done) => toast(done.message));
  return (
    <FormState.Provider value={state}>
      <form onSubmit={send} className="grid gap-8">
        <RadioCards
          name="setting"
          legend="What matters most?"
          initial={saved.setting}
          options={Object.entries(SETTING_TEXT).map(([value, text]) => ({ value, ...text }))}
        />
        <div className="grid gap-4">
          <RadioCards
            name="scope"
            legend="Which models may Heimdall use?"
            initial={scope}
            onPick={setScope}
            options={[
              { value: 'any', name: 'Any model', can: 'Heimdall picks from all of them.' },
              { value: 'some', name: 'Only models I choose', can: 'Choose at least two.' },
              {
                value: 'one',
                name: 'One model only',
                can: 'Every request uses it. Heimdall never switches to another.',
              },
            ]}
          />
          {scope === 'some' ? (
            <ModelPicker
              name="models"
              label="Allowed models"
              initial={saved.models}
              workspace={workspace}
              gone={saved.no_longer_available ?? []}
            />
          ) : null}
          {scope === 'one' ? (
            <ModelPicker
              single
              name="pinned"
              label="Pinned model"
              initial={saved.pinned_model ? [saved.pinned_model] : []}
              workspace={workspace}
              gone={saved.no_longer_available ?? []}
            />
          ) : null}
        </div>
        {targets ? (
          <div className="grid gap-4">
            <input type="hidden" name="mode_before" value={saved.connection_mode ?? 'any'} />
            <input type="hidden" name="targets_before" value={before.join('\n')} />
            {unknown.length > 0 ? (
              <p className="hd-notice">
                Heimdall no longer knows {unknown.map((each) => each.id).join(', ')}. It stays saved
                and serves nothing until you untick it below.
                {stopped ? ' Until you choose another connection, no request can be served.' : ''}
              </p>
            ) : null}
            <RadioCards
              name="connection_mode"
              legend="Which connections may Heimdall use?"
              initial={mode}
              onPick={setMode}
              options={[
                { value: 'any', name: 'Any connection', can: 'Heimdall picks for each request.' },
                {
                  value: 'prefer',
                  name: 'Prefer these connections',
                  can: 'Tried in your order. Others are used only if these cannot serve.',
                },
                {
                  value: 'only',
                  name: 'Only these connections',
                  can: 'Every other provider stays out.',
                },
              ]}
            />
            {mode !== 'any' ? (
              <TargetPicker ordered legend="Connections" choices={targets} initial={before} />
            ) : null}
          </div>
        ) : (
          <p role="alert" className="hd-error">
            The connection choices could not be loaded, so they stay as saved. Reload the page to
            change them.
          </p>
        )}
        <details className="hd-more">
          <summary>
            Models to never use{saved.blocked.length ? ` (${saved.blocked.length})` : ''}
          </summary>
          <div className="pt-4">
            <ModelPicker
              name="blocked"
              label="Never used"
              initial={saved.blocked}
              workspace={workspace}
              gone={saved.no_longer_available ?? []}
            />
          </div>
        </details>
        <fieldset className="hd-set">
          <legend>Your data</legend>
          <label className="hd-card">
            <input
              type="checkbox"
              name="no_training"
              aria-label="Keep my data out of training"
              defaultChecked={saved.no_training}
            />
            <span>
              <strong>Keep my data out of training</strong>
              <small>
                Skips companies that store your messages or train on them. This leaves few or no
                free models.
              </small>
            </span>
          </label>
        </fieldset>
        <div className="hd-save">
          {error ? (
            <p role="alert" className="hd-error">
              {error}
            </p>
          ) : null}
          <button type="submit" className="hd-btn hd-btn--main" disabled={pending || held}>
            {pending ? 'Saving…' : 'Save changes'}
          </button>
        </div>
      </form>
    </FormState.Provider>
  );
}

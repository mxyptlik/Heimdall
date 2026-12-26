'use client';

import { useState } from 'react';
import type { Routing } from '@/lib/workspace-api';
import { setRouting } from '@/lib/workspace-actions';
import { SETTING_TEXT } from '@/lib/workspace-words';
import { RadioCards } from './choices';
import { useSend } from './form-dialog';
import { ModelPicker } from './model-list';
import { FormState, useFormState } from './save-hold';
import { useToast } from './toast';

/** Everything a workspace chooses about models, saved together. */
export function RoutingForm({ workspace, saved }: { workspace: string; saved: Routing }) {
  const [scope, setScope] = useState(saved.models.length ? 'some' : 'any');
  const toast = useToast();
  const fields = { workspace, version: saved.version };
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
        </div>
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

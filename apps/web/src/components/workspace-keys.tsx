import Link from 'next/link';
import { ActionForm } from '@/components/action-form';
import { createKey } from '@/lib/workspace-actions';
import { day, dollars, type Key, type Result } from '@/lib/workspace-api';

export const KEY_ACCESS: Record<Key['access'], string> = {
  call: 'Use models, and see its own requests',
  read: 'Only see the log of requests',
  full: 'Use models, and see everyone’s requests',
};

/** `$1.20 of $5.00 a day`, or only what was spent when there is no limit. */
export function spending(key: Key): string {
  if (key.limit === null) return `${dollars(key.spent)}, no limit`;
  const period = key.limit_period ? ` a ${key.limit_period}` : ' in total';
  return `${dollars(key.spent)} of ${dollars(key.limit)}${period}`;
}

/** What can be set on a key, both when it is made and later. */
export function KeyFields({ current }: { current?: Key }) {
  return (
    <>
      <div className="heimdall-field">
        <label htmlFor="key-name">Name</label>
        <input id="key-name" name="name" required maxLength={100} defaultValue={current?.name} />
      </div>
      <div className="heimdall-field">
        <label htmlFor="key-days">Stops working after</label>
        <select id="key-days" name="days" defaultValue={current ? 'keep' : '90'}>
          {current ? <option value="keep">No change ({day(current.expires_at)})</option> : null}
          <option value="1">1 day</option>
          <option value="7">7 days</option>
          <option value="30">30 days</option>
          <option value="90">90 days</option>
          <option value="365">1 year</option>
          <option value="">Never</option>
        </select>
      </div>
      <div className="heimdall-field">
        <label htmlFor="key-limit">Most it may spend, in dollars (optional)</label>
        <input
          id="key-limit"
          name="limit"
          type="number"
          min={0}
          max={1000000}
          step="any"
          defaultValue={current?.limit ? dollars(current.limit).slice(1) : undefined}
        />
      </div>
      <div className="heimdall-field">
        <label htmlFor="key-period">That limit starts again</label>
        <select id="key-period" name="period" defaultValue={current?.limit_period ?? ''}>
          <option value="">Never</option>
          <option value="day">Every day</option>
          <option value="week">Every Monday</option>
          <option value="month">Every month</option>
        </select>
      </div>
      <div className="heimdall-field">
        <label htmlFor="key-access">What it can do</label>
        <select id="key-access" name="access" defaultValue={current?.access ?? 'call'}>
          {Object.entries(KEY_ACCESS).map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>
      </div>
      <div className="heimdall-field">
        <label htmlFor="key-per-minute">Most requests a minute (optional)</label>
        <input
          id="key-per-minute"
          name="per_minute"
          type="number"
          min={1}
          max={100000}
          defaultValue={current?.requests_per_minute ?? undefined}
        />
      </div>
      <div className="heimdall-field">
        <label htmlFor="key-models">Only these models, one on each line (optional)</label>
        <textarea
          id="key-models"
          name="models"
          rows={3}
          defaultValue={current?.models.join('\n')}
        />
      </div>
    </>
  );
}

export function WorkspaceKeys({
  workspace,
  active,
  keys,
}: {
  workspace: string;
  active: boolean;
  keys: Result<{ keys: readonly Key[] }>;
}) {
  const home = `/workspaces/${encodeURIComponent(workspace)}/keys`;
  return (
    <section aria-labelledby="keys">
      <h2 id="keys">API keys</h2>
      {!keys.ok ? (
        <p role="alert">{keys.message}</p>
      ) : keys.value.keys.length === 0 ? (
        <p>No keys yet.</p>
      ) : (
        <div className="overflow-x-auto" tabIndex={0} role="group" aria-label="API keys table">
          <table aria-label="API keys">
            <thead>
              <tr>
                <th scope="col">Name</th>
                <th scope="col">Ends in</th>
                <th scope="col">Status</th>
                <th scope="col">Spent</th>
                <th scope="col">Expires</th>
                <th scope="col">Last used</th>
              </tr>
            </thead>
            <tbody>
              {keys.value.keys.map((key) => (
                <tr key={key.id}>
                  <td>
                    <Link href={`${home}/${encodeURIComponent(key.id)}`}>{key.name}</Link>
                  </td>
                  <td>
                    <code>{key.ending}</code>
                  </td>
                  <td>{key.status}</td>
                  <td>{spending(key)}</td>
                  <td>{day(key.expires_at)}</td>
                  <td>{day(key.last_used_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {active ? (
        <section className="heimdall-card" aria-labelledby="new-key">
          <h3 id="new-key">Create a key</h3>
          <ActionForm
            action={createKey}
            fields={{ workspace }}
            submitLabel="Create key"
            secretLabel="New API key:"
          >
            <KeyFields />
          </ActionForm>
          <p>
            Then <Link href="/setup">connect your agent</Link> with the new key.
          </p>
        </section>
      ) : null}
    </section>
  );
}

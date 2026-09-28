import { requireOperator, operatorApi } from '@/lib/operator-session';
import { OperatorForm } from '@/components/operator-form';
import {
  addAllowlistAction,
  removeAllowlistAction,
  setRegistrationModeAction,
} from '@/lib/operator-actions';

export const metadata = { title: 'Registration controls' };

interface RegistrationConfig {
  readonly mode: string;
  readonly allowlist: readonly { email: string; note: string | null; addedAt: string }[];
  readonly audit: readonly {
    email: string;
    decision: string;
    reason: string;
    mode: string;
    at: string;
  }[];
}

/**
 * Registration controls (FE071/FE072). Toggle invite-only/open and manage the
 * email allowlist. Closing registration never erases users or blocks existing
 * login; every decision is audited.
 */
export default async function AdminRegistrationPage() {
  const session = await requireOperator();
  const result = await operatorApi<RegistrationConfig>('/console/v1/operator/registration', {
    session,
  });
  if (!result.ok) {
    return (
      <>
        <h1>Registration</h1>
        <div className="heimdall-notice" role="alert">
          {result.message} (HTTP {result.status})
        </div>
      </>
    );
  }
  const { mode, allowlist, audit } = result.value;
  return (
    <>
      <h1>Registration</h1>
      <section className="heimdall-card" aria-labelledby="mode-heading">
        <h2 id="mode-heading">Admission mode</h2>
        <p role="status">
          Current mode: <strong>{mode}</strong>
        </p>
        <OperatorForm
          action={setRegistrationModeAction}
          fields={{ mode: mode === 'open' ? 'invite-only' : 'open' }}
          submitLabel={mode === 'open' ? 'Switch to invite-only' : 'Switch to open'}
        />
        <p>
          Invite-only admits only allowlisted verified addresses. Open admits any verified address.
          Unverified addresses are never admitted in either mode.
        </p>
      </section>
      <section className="heimdall-card" aria-labelledby="allowlist-heading">
        <h2 id="allowlist-heading">Email allowlist</h2>
        {allowlist.length === 0 ? (
          <p role="status">No allowlisted addresses.</p>
        ) : (
          <table tabIndex={0}>
            <caption>Allowlisted addresses</caption>
            <thead>
              <tr>
                <th scope="col">Email</th>
                <th scope="col">Note</th>
                <th scope="col">Added</th>
                <th scope="col">Action</th>
              </tr>
            </thead>
            <tbody>
              {allowlist.map((entry) => (
                <tr key={entry.email}>
                  <td>{entry.email}</td>
                  <td>{entry.note ?? '—'}</td>
                  <td>{new Date(entry.addedAt).toISOString().slice(0, 10)}</td>
                  <td>
                    <OperatorForm
                      action={removeAllowlistAction}
                      fields={{ email: entry.email }}
                      submitLabel="Remove"
                    />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <OperatorForm action={addAllowlistAction} fields={{}} submitLabel="Add address">
          <div className="heimdall-field">
            <label htmlFor="allow-email">Email</label>
            <input id="allow-email" name="email" type="email" required />
          </div>
          <div className="heimdall-field">
            <label htmlFor="allow-note">Note (optional)</label>
            <input id="allow-note" name="note" maxLength={200} />
          </div>
        </OperatorForm>
      </section>
      <section className="heimdall-card" aria-labelledby="audit-heading">
        <h2 id="audit-heading">Admission audit</h2>
        {audit.length === 0 ? (
          <p role="status">No admission decisions recorded yet.</p>
        ) : (
          <table tabIndex={0}>
            <caption>Recent admission decisions</caption>
            <thead>
              <tr>
                <th scope="col">Email</th>
                <th scope="col">Decision</th>
                <th scope="col">Reason</th>
                <th scope="col">Mode</th>
              </tr>
            </thead>
            <tbody>
              {audit.slice(0, 25).map((entry, index) => (
                <tr key={`${entry.email}-${index}`}>
                  <td>{entry.email}</td>
                  <td>{entry.decision}</td>
                  <td>{entry.reason}</td>
                  <td>{entry.mode}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </>
  );
}

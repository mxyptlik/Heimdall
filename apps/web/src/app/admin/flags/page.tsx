import { requireOperator, operatorApi } from '@/lib/operator-session';
import { OperatorForm } from '@/components/operator-form';
import { setFlagRuleAction } from '@/lib/operator-actions';

export const metadata = { title: 'Feature flags' };

interface FlagsData {
  readonly declarations: readonly {
    flagId: string;
    owner: string;
    description: string;
    defaultEnabled: boolean;
    protected: boolean;
    dependencies: readonly string[];
  }[];
  readonly rules: readonly {
    flagId: string;
    scope: string;
    scopeId: string | null;
    enabled: boolean;
    reason: string;
    revision: number;
  }[];
}

/**
 * Feature-flag control (FE069/FE072). Every capability is registered here with
 * its owner, default, dependencies and protection. A protected safety invariant
 * has no disable form at all; the server also refuses the change, so this is
 * defence in depth rather than the only control.
 */
export default async function AdminFlagsPage() {
  const session = await requireOperator();
  const result = await operatorApi<FlagsData>('/console/v1/operator/flags', { session });
  if (!result.ok) {
    return (
      <>
        <h1>Feature flags</h1>
        <div className="heimdall-notice" role="alert">
          {result.message} (HTTP {result.status})
        </div>
      </>
    );
  }
  const { declarations, rules } = result.value;
  return (
    <>
      <h1>Feature flags</h1>
      <p className="heimdall-lede">
        Rules are evaluated deny-wins across platform, region, tenant and user scopes, and every
        dependency is evaluated too. Safety invariants cannot be disabled by any scope.
      </p>
      <table tabIndex={0}>
        <caption>Registered capabilities</caption>
        <thead>
          <tr>
            <th scope="col">Flag</th>
            <th scope="col">Owner</th>
            <th scope="col">Default</th>
            <th scope="col">Dependencies</th>
            <th scope="col">Protected</th>
            <th scope="col">Rules</th>
          </tr>
        </thead>
        <tbody>
          {declarations.map((declaration) => (
            <tr key={declaration.flagId}>
              <td>
                <code>{declaration.flagId}</code>
                <br />
                <span className="heimdall-console-role">{declaration.description}</span>
              </td>
              <td>{declaration.owner}</td>
              <td>{declaration.defaultEnabled ? 'on' : 'off'}</td>
              <td>
                {declaration.dependencies.length === 0 ? '—' : declaration.dependencies.join(', ')}
              </td>
              <td>{declaration.protected ? 'yes — invariant' : 'no'}</td>
              <td>{rules.filter((rule) => rule.flagId === declaration.flagId).length}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <section className="heimdall-card" aria-labelledby="set-rule-heading">
        <h2 id="set-rule-heading">Set a rule</h2>
        <OperatorForm action={setFlagRuleAction} fields={{}} submitLabel="Apply rule">
          <div className="heimdall-field">
            <label htmlFor="flag-id">Flag</label>
            <select id="flag-id" name="flagId" defaultValue="mock-billing">
              {declarations
                .filter((declaration) => !declaration.protected)
                .map((declaration) => (
                  <option key={declaration.flagId} value={declaration.flagId}>
                    {declaration.flagId}
                  </option>
                ))}
            </select>
          </div>
          <div className="heimdall-field">
            <label htmlFor="flag-scope">Scope</label>
            <select id="flag-scope" name="scope" defaultValue="platform">
              <option value="platform">platform</option>
              <option value="region">region</option>
              <option value="tenant">tenant</option>
              <option value="user">user</option>
            </select>
          </div>
          <div className="heimdall-field">
            <label htmlFor="flag-scope-id">Scope id (required unless platform)</label>
            <input id="flag-scope-id" name="scopeId" maxLength={128} />
          </div>
          <div className="heimdall-field">
            <label htmlFor="flag-enabled">Effect</label>
            <select id="flag-enabled" name="enabled" defaultValue="false">
              <option value="false">disable</option>
              <option value="true">enable</option>
            </select>
          </div>
          <div className="heimdall-field">
            <label htmlFor="flag-reason">Reason (required, audited)</label>
            <input id="flag-reason" name="reason" required minLength={4} maxLength={300} />
          </div>
        </OperatorForm>
      </section>
      <section className="heimdall-card" aria-labelledby="current-rules">
        <h2 id="current-rules">Current rules</h2>
        {rules.length === 0 ? (
          <p role="status">No rules set; every flag uses its declared default.</p>
        ) : (
          <table tabIndex={0}>
            <caption>Rules by flag and scope</caption>
            <thead>
              <tr>
                <th scope="col">Flag</th>
                <th scope="col">Scope</th>
                <th scope="col">Scope id</th>
                <th scope="col">Effect</th>
                <th scope="col">Reason</th>
                <th scope="col">Revision</th>
              </tr>
            </thead>
            <tbody>
              {rules.map((rule, index) => (
                <tr key={`${rule.flagId}-${rule.scope}-${rule.scopeId}-${index}`}>
                  <td>
                    <code>{rule.flagId}</code>
                  </td>
                  <td>{rule.scope}</td>
                  <td>{rule.scopeId ?? '—'}</td>
                  <td>{rule.enabled ? 'enabled' : 'disabled'}</td>
                  <td>{rule.reason}</td>
                  <td>{rule.revision}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </>
  );
}

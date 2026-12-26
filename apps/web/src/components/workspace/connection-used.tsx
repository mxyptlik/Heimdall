import type { ConnectionsData, Receipt, Usage } from '@/lib/workspace-api';

type Attempt = Receipt['attempts'][number];
type Known = Pick<ConnectionsData, 'connections' | 'providers'>;

/** The name the workspace gave the connection, or the provider's name once it was removed. */
function connectionName(attempt: Attempt, known: Known | null): string | null {
  const saved = known?.connections.find((each) => each.id === attempt.connection_id);
  if (saved) return `${saved.label} (${saved.provider_name})`;
  const provider = attempt.connection_provider;
  return known?.providers.find((each) => each.id === provider)?.name ?? provider ?? null;
}

/** On a receipt: the connection used and, if the request was switched, to which one and why. */
export function ConnectionUsed({
  attempts,
  succeeded,
  known,
}: {
  attempts: readonly Attempt[];
  succeeded: boolean;
  known: Known | null;
}) {
  const last = attempts.at(-1);
  const used = last ? connectionName(last, known) : null;
  // Calls recorded before connections were noted, or made without one, have nothing to show.
  if (!last || !used) return null;
  const others = attempts.filter(
    (each) => each.connection_provider && each.connection_id !== last.connection_id,
  );
  const before = [...new Set(others.map((each) => connectionName(each, known)))].join(', ');
  return (
    <section aria-labelledby="connection" className="grid gap-2 [overflow-wrap:anywhere]">
      <h2 id="connection">Which connection?</h2>
      <p>
        {succeeded ? 'Answered through' : 'Last tried'}: {used}.
      </p>
      {before ? (
        <>
          <p>
            Switched from {before} to {used}.
          </p>
          {/* How a connection was first picked is not why the request moved to it. */}
          <p>
            {last.fallback_why ??
              'An earlier connection did not serve this request, so another was tried.'}
          </p>
        </>
      ) : (
        <>
          {last.connection_fallback ? <p>Switched to {used}.</p> : null}
          {last.fallback_why ? <p>{last.fallback_why}</p> : null}
          {last.why ? <p>{last.why}</p> : null}
        </>
      )}
    </section>
  );
}

/** On the usage list split by connection: how many requests were switched to this one, and why. */
export function SwitchedHere({ by, group }: { by: string; group: Usage['groups'][number] }) {
  // The server counts fallbacks for every split; only a connection can be switched to.
  const switched = group.fallback_requests;
  if (by !== 'connection' || !switched) return null;
  return (
    <span className="hd-hint block">
      {switched === 1 ? '1 request was' : `${switched.toLocaleString('en')} requests were`} switched
      to this connection. {group.fallback_why}
    </span>
  );
}

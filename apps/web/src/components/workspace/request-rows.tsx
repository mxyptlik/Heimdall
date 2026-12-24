import Link from 'next/link';
import type { LoggedRequest, RequestState } from '@/lib/workspace-api';
import { dollars, STATE_TEXT, words } from '@/lib/workspace-words';
import { LocalTime } from './local-time';

const TONE: Record<RequestState, string> = {
  succeeded: 'hd-badge--good',
  running: '',
  failed: 'hd-badge--bad',
  cancelled: 'hd-badge--warn',
  unknown: 'hd-badge--warn',
};

export function StateBadge({ state }: { state: RequestState }) {
  return <span className={`hd-badge ${TONE[state]}`}>{STATE_TEXT[state]}</span>;
}

/** Requests, newest first. Each opens its own page with the rest. */
export function RequestRows({
  home,
  requests,
}: {
  home: string;
  requests: readonly LoggedRequest[];
}) {
  return (
    <div className="hd-panel overflow-x-auto p-0" tabIndex={0} role="group" aria-label="Requests">
      <table className="hd-table" aria-label="Requests">
        <thead>
          <tr>
            <th scope="col">When</th>
            <th scope="col" className="max-[640px]:hidden">
              Model
            </th>
            <th scope="col" className="max-[720px]:hidden">
              Kind of work
            </th>
            <th scope="col" className="max-[720px]:hidden">
              Key
            </th>
            <th scope="col">Result</th>
            <th scope="col">Cost</th>
          </tr>
        </thead>
        <tbody>
          {requests.map((each) => (
            <tr key={each.request_id}>
              <td className="min-[641px]:whitespace-nowrap">
                <Link href={`${home}/logs/${encodeURIComponent(each.request_id)}`}>
                  <LocalTime at={each.created_at} />
                </Link>
                {/* On a phone the model has no column of its own. */}
                <span className="block text-xs text-muted [overflow-wrap:anywhere] min-[641px]:hidden">
                  {each.model ?? '—'}
                </span>
              </td>
              <td className="[overflow-wrap:anywhere] max-[640px]:hidden">{each.model ?? '—'}</td>
              <td className="max-[720px]:hidden">{words(each.task)}</td>
              <td className="max-[720px]:hidden">{each.key?.name ?? '—'}</td>
              <td>
                <StateBadge state={each.state} />
              </td>
              <td>{each.cost === null ? 'Not known yet' : dollars(each.cost)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

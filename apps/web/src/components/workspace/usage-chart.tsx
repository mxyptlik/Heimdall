import type { Usage } from '@/lib/workspace-api';
import { count, dollars, stepName } from '@/lib/workspace-words';

/** Spending over time, one bar for each hour, day or month. The same numbers are in a table. */
export function UsageChart({ usage }: { usage: Usage }) {
  const { steps, step } = usage;
  const byCost = Number(usage.total.cost) > 0;
  const size = (each: Usage['steps'][number]) => (byCost ? Number(each.cost) : each.requests);
  const most = Math.max(...steps.map(size));
  const top = steps.find((each) => size(each) === most);
  const first = steps[0];
  const last = steps[steps.length - 1];
  if (!top || !first || !last) return null;
  const what = byCost ? 'Spending' : 'Requests';
  return (
    <figure className="m-0 grid gap-3">
      <figcaption className="flex justify-between gap-4">
        <span className="font-semibold">
          {what} each {step}
        </span>
        <span className="hd-hint">
          Most: {byCost ? dollars(top.cost) : count(top.requests)}, {stepName(top.at, step)}
        </span>
      </figcaption>
      <div className="hd-chart" aria-hidden="true">
        {steps.map((each, at) => (
          <div key={each.at} className="hd-chart-step">
            <span style={{ height: `${most ? (size(each) / most) * 100 : 0}%` }} />
            <p className={at < steps.length / 2 ? 'left-0' : 'right-0'}>
              <strong>{dollars(each.cost)}</strong>
              {count(each.requests)} requests
              <small>{stepName(each.at, step)}</small>
            </p>
          </div>
        ))}
      </div>
      <div className="hd-hint flex justify-between" aria-hidden="true">
        <span>{stepName(first.at, step)}</span>
        <span>{stepName(last.at, step)}</span>
      </div>
      <details className="hd-more justify-self-start">
        <summary>See these numbers as a table</summary>
        <div className="overflow-x-auto">
          <table className="hd-table" aria-label={`Usage each ${step}`}>
            <thead>
              <tr>
                <th scope="col">When (UTC)</th>
                <th scope="col">Requests</th>
                <th scope="col">Failed</th>
                <th scope="col">Cost</th>
              </tr>
            </thead>
            <tbody>
              {steps.map((each) => (
                <tr key={each.at}>
                  <td>{stepName(each.at, step)}</td>
                  <td>{count(each.requests)}</td>
                  <td>{count(each.failed)}</td>
                  <td>{dollars(each.cost)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </figure>
  );
}

export function UsageTotals({ usage }: { usage: Usage }) {
  const { total } = usage;
  const facts = [
    ['Spent', dollars(total.cost)],
    ['Requests', count(total.requests)],
    ['Failed', count(total.failed)],
    ['Tokens in', count(total.input_tokens)],
    ['Tokens out', count(total.output_tokens)],
  ] as const;
  return (
    <dl className="hd-panel grid grid-cols-[repeat(auto-fit,minmax(110px,1fr))] gap-4">
      {facts.map(([name, value]) => (
        <div key={name}>
          <dt className="hd-hint">{name}</dt>
          <dd className="m-0 text-xl font-semibold">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

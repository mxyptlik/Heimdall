import { modelCount } from '@/lib/model-count';
import Link from 'next/link';
import { RequestRows } from '@/components/workspace/request-rows';
import { PageHead, Shell } from '@/components/workspace/shell';
import { api, type Key, type LoggedRequest, type Routing } from '@/lib/workspace-api';
import { load } from '@/lib/workspace-page';
import { dollars, SETTING_TEXT } from '@/lib/workspace-words';

export const metadata = { title: 'Overview', robots: { index: false } };

type Params = { params: Promise<{ workspaceId: string }> };

export default async function OverviewPage({ params }: Params) {
  const { workspaceId } = await params;
  const loaded = await load(workspaceId, '');
  if (loaded.problem !== undefined) return loaded.problem;
  const { me, workspace } = loaded;
  const home = `/workspaces/${encodeURIComponent(workspace.id)}`;
  const manages = workspace.role === 'owner' || workspace.role === 'admin';
  const usesKeys = workspace.role !== 'viewer';
  const [keys, log, routing] = await Promise.all([
    usesKeys ? api<{ keys: readonly Key[] }>(`/v1${home}/keys`) : null,
    api<{ requests: readonly LoggedRequest[] }>(`/v1${home}/requests?limit=5`),
    api<Routing>(`/v1${home}/routing`),
  ]);
  const requests = log.ok ? log.value.requests : [];
  const hasKey = keys?.ok ? keys.value.keys.some((key) => key.status === 'active') : false;
  const steps = [
    { done: hasKey, name: 'Create an API key', why: 'Your agent uses it to sign in.', to: '/keys' },
    {
      done: requests.length > 0,
      name: 'Connect your agent',
      why: 'Copy the settings for Claude Code, Codex, OpenCode or your own code.',
      to: '/connect',
    },
    {
      done: routing.ok && routing.value.version !== null,
      name: manages ? 'Choose your models' : 'See which models are used',
      why: 'Optional. Heimdall already picks good value on its own.',
      to: '/models',
    },
  ];
  const cap = Number(workspace.cap);
  const used = cap > 0 ? Math.min(100, (Number(workspace.spent) / cap) * 100) : 0;

  return (
    <Shell email={me.email} workspace={workspace} page="">
      <PageHead title="Overview" />
      {usesKeys && keys?.ok && log.ok && !(hasKey && requests.length > 0) ? (
        <section aria-labelledby="start" className="grid gap-3">
          <h2 id="start">Get started</h2>
          <ol className="hd-rows">
            {steps.map((step) => (
              <li key={step.to} className="hd-row">
                <span className="min-w-0 flex-1">
                  <strong className="block">{step.name}</strong>
                  <span className="hd-hint">{step.why}</span>
                </span>
                {step.done ? (
                  <span className="hd-badge hd-badge--good">Done</span>
                ) : (
                  <Link className="hd-btn" href={`${home}${step.to}`}>
                    Open<span className="sr-only">: {step.name}</span>
                  </Link>
                )}
              </li>
            ))}
          </ol>
        </section>
      ) : null}
      <section aria-labelledby="spending" className="hd-panel">
        <h2 id="spending">Spending</h2>
        <p className="mt-2">
          <strong className="text-2xl">{dollars(workspace.spent)}</strong>{' '}
          <span className="hd-hint">of {dollars(workspace.cap)}</span>
        </p>
        <div className="hd-bar" aria-hidden="true">
          <span style={{ width: `${used}%` }} />
        </div>
        <p className="hd-hint mt-3">
          Heimdall stops at this limit. Up to {workspace.requests_per_minute.toLocaleString('en')}{' '}
          requests a minute, {workspace.concurrent_requests.toLocaleString('en')} at the same time.
        </p>
        <p className="mt-3">
          <Link href={`${home}/usage`}>See what it was spent on</Link>
        </p>
      </section>
      {workspace.own_key ? (
        <section aria-labelledby="own-spending" className="hd-panel">
          <h2 id="own-spending">Spending on your own provider keys</h2>
          <p className="mt-2">
            <strong className="text-2xl">{dollars(workspace.own_key.spent)}</strong>{' '}
            <span className="hd-hint">
              {workspace.own_key.limit === null
                ? 'with no limit'
                : `of ${dollars(workspace.own_key.limit)}`}
            </span>
          </p>
          <p className="hd-hint mt-3">
            Your provider bills you for this. It does not count toward the limit above.{' '}
            <Link href={`${home}/settings`}>Settings</Link>
          </p>
        </section>
      ) : null}
      {routing.ok ? (
        <p>
          Heimdall is set to{' '}
          <strong>
            {(SETTING_TEXT[routing.value.setting]?.name ?? routing.value.setting).toLowerCase()}
          </strong>
          , with {modelCount(routing.value.models_left)} to choose from.{' '}
          <Link href={`${home}/models`}>{manages ? 'Change this' : 'See more'}</Link>
        </p>
      ) : null}
      {log.ok && requests.length === 0 ? null : (
        <section aria-labelledby="latest" className="grid gap-3">
          <div className="flex items-center justify-between gap-4">
            <h2 id="latest">Latest requests</h2>
            <Link href={`${home}/logs`}>See all</Link>
          </div>
          {log.ok ? (
            <RequestRows home={home} requests={requests} />
          ) : (
            <p role="alert">{log.message}</p>
          )}
        </section>
      )}
    </Shell>
  );
}

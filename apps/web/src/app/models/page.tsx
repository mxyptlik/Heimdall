import { SiteChrome } from '@/components/site-chrome';
import Link from 'next/link';

export const metadata = { title: 'Models', alternates: { canonical: '/models' } };

export default function ModelsPage() {
  return (
    <SiteChrome>
      <section className="heimdall-hero">
        <h1>Know what your models can do.</h1>
        <p className="heimdall-lede">
          Model profiles give routing a factual foundation: supported inputs, context capacity, tool
          support, prices and measured performance. Your workspace catalog shows the evidence
          available to your policy, with missing information marked as unknown.
        </p>
        <div className="heimdall-notice" role="status">
          No live catalog is published here. Model availability depends on a configured provider and
          reviewed catalog evidence.
        </div>
      </section>
      <section className="heimdall-section">
        <h2>A report card, with sources.</h2>
        <dl>
          <dt>Provider catalog and documentation</dt>
          <dd>
            Model identity, declared capability, context limits and published prices. A declaration
            is not a measured quality result.
          </dd>
          <dt>Held-out evaluations</dt>
          <dd>
            Workload-specific quality, latency and reliability, when a reviewed evaluation has been
            run.
          </dd>
          <dt>Supporting benchmarks</dt>
          <dd>
            Additional context with provenance and licensing constraints. A public benchmark alone
            does not make a model eligible.
          </dd>
          <dt>Freshness and uncertainty</dt>
          <dd>
            Source revisions and evidence age help explain a decision. Missing prices and
            measurements stay unknown.
          </dd>
        </dl>
      </section>
      <section className="heimdall-section">
        <h2>Explore the catalog your application actually uses.</h2>
        <p>
          The public page does not expose tenant catalogs or advertise fixture profiles as live
          models. Sign in to inspect your workspace&apos;s available profiles and routing
          constraints.
        </p>
        <div className="heimdall-actions">
          <Link className="heimdall-button" href="/console/models">
            Open workspace models
          </Link>
          <Link href="/docs/concepts/routing">How profiles inform routing</Link>
        </div>
      </section>
    </SiteChrome>
  );
}

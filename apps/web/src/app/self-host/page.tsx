import Link from 'next/link';
import { SiteChrome } from '@/components/site-chrome';

export const metadata = { title: 'Self-host', alternates: { canonical: '/self-host' } };

/**
 * Self-host page (FE030). States the real distribution status: the gateway is a
 * service with a Postgres database in this repository, and no container image or
 * package has been published. It does not imply a one-command install that does
 * not exist.
 */
export default function SelfHostPage() {
  return (
    <SiteChrome>
      <section className="heimdall-hero">
        <h1>Your gateway. Your environment.</h1>
        <p className="heimdall-lede">
          Run the gateway and PostgreSQL in your own environment, with forward-only database
          migrations. You control the deployment and configure the services used for live routing.
        </p>
        <div className="heimdall-notice" role="status">
          <strong>Distribution status:</strong> no container image or package has been published.
          Use the repository&apos;s build and local-development instructions. A local build is not a
          published production image or a release guarantee.
        </div>
      </section>

      <section className="heimdall-section" aria-labelledby="requirements">
        <h2 id="requirements">What it needs</h2>
        <ul>
          <li>Node.js and pnpm for the gateway, or a compiled build output.</li>
          <li>
            PostgreSQL. Migrations run forward from a base state and apply cleanly to a fresh
            schema.
          </li>
          <li>
            Account authentication and session configuration. Email/password is supported; an OIDC
            provider adds federated sign-in. Development email codes can be logged locally.
          </li>
          <li>
            A model provider connection for live inference. It is optional: without one, readiness
            correctly reports not ready.
          </li>
          <li>
            A configured classifier and evidence-backed model catalog for live routing. Booting the
            service or loading example profiles does not establish routing readiness.
          </li>
        </ul>
      </section>

      <section className="heimdall-section" aria-labelledby="not-needed">
        <h2 id="not-needed">What it does not need</h2>
        <ul>
          <li>No Redis, queue broker or object store is required to boot.</li>
          <li>No third-party analytics vendor; analytics are first-party and off by default.</li>
          <li>No payment provider; billing is a self-contained demonstration.</li>
          <li>No outbound mail until a recipient and sender are configured.</li>
        </ul>
      </section>

      <section className="heimdall-section" aria-labelledby="config">
        <h2 id="config">Configuration</h2>
        <p>
          Start with <code>.env.example</code> and the repository&apos;s environment guide. Replace
          sample defaults where required and keep real secrets in your secret storage. A gateway
          with no connection wrapping material still starts — it refuses a connection creation with
          a clear message instead of falling back to plaintext.
        </p>
      </section>

      <section className="heimdall-section" aria-labelledby="local-endpoint">
        <h2 id="local-endpoint">Connect a private model endpoint</h2>
        <p>
          A hosted endpoint may not target loopback, private, link-local or metadata addresses,
          which protects the gateway from being used as an SSRF pivot. An OpenAI-compatible endpoint
          on a private network is supported through a provider connection that requires the explicit
          private-network consent flag.
        </p>
      </section>

      <section className="heimdall-section" aria-labelledby="next">
        <h2 id="next">Next</h2>
        <p>
          <Link href="/setup">Integration setup</Link> covers the client side; the{' '}
          <Link href="/docs/getting-started">getting-started guide</Link> covers the gateway itself.
        </p>
      </section>
    </SiteChrome>
  );
}

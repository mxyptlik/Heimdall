import Link from 'next/link';
import { CodeBlock } from './code-block';
import { loadExample } from '@/lib/examples';
import { ThemeToggle } from './theme-toggle';
import { RoutingStory } from './routing-story';

export function HomeSections() {
  return (
    <div className="heimdall-home-sections">
      <section className="heimdall-control-details" aria-label="Application control">
        <p>
          Move model choice out of your application code. Set quality, capability, latency and spend
          requirements once, then let Heimdall evaluate the eligible routes for each request.
        </p>
        <div>
          <p>Your credentials. Your policy. Your execution.</p>
          <Link href="/product">See how the gateway works</Link>
        </div>
      </section>
      <RoutingStory />
      <section className="heimdall-workload-editorial" aria-labelledby="workloads-heading">
        <h2 id="workloads-heading">Built around your work.</h2>
        <div>
          <article>
            <h3>Coding agents</h3>
            <p>
              Choose the model and narrow visible tools while your harness owns the loop and
              execution. Start with the DeepSeek Harness connector.
            </p>
            <Link href="/docs/guides/recipes#deepseek-harness">Connect a coding agent</Link>
          </article>
          <article>
            <h3>Chat applications</h3>
            <p>
              Route each model invocation under your application&apos;s quality and latency
              requirements. Conversation history stays in your application.
            </p>
            <Link href="/docs/guides/recipes#chat-and-rag">Build a chat integration</Link>
          </article>
          <article>
            <h3>RAG applications</h3>
            <p>
              Bring the retrieved context. Heimdall considers the assembled request&apos;s capacity
              and routing constraints.
            </p>
            <Link href="/docs/guides/recipes#chat-and-rag">Route a RAG request</Link>
          </article>
        </div>
      </section>
      <section className="heimdall-home-code" aria-labelledby="first-request">
        <div>
          <h2 id="first-request">Make your first call.</h2>
          <p>
            Use Python or TypeScript from your server, or connect an OpenAI-compatible client. Your
            API key stays in your environment.
          </p>
          <Link href="/setup">Installation and integration guides</Link>
          <p className="heimdall-diagram-caption">
            SDKs are available from source; registry publication is pending. Use your actual policy
            reference.
          </p>
        </div>
        <CodeBlock language="python" code={loadExample('python-first-request.py')} />
      </section>
      <section className="heimdall-home-faq" aria-labelledby="faq-heading">
        <h2 id="faq-heading">Before you build.</h2>
        <details>
          <summary>Does Heimdall run my tools?</summary>
          <p>
            It selects the allowed tool set. Your application executes tool calls and controls side
            effects.
          </p>
        </details>
        <details>
          <summary>Can I bring my own provider?</summary>
          <p>
            BYOK is the default. Add a provider connection in your workspace. Platform-funded
            inference needs a separate entitlement; a failed customer connection does not silently
            switch funding sources.
          </p>
        </details>
        <details>
          <summary>Where does model evidence come from?</summary>
          <p>
            Profiles combine provider catalog metadata, official capability documentation and
            reviewed workload evaluations. Fixture profiles remain labeled, and public benchmarks
            alone do not establish eligibility.
          </p>
          <Link href="/models">Understand model profiles</Link>
        </details>
        <details>
          <summary>Can I self-host?</summary>
          <p>
            Build the gateway from the repository with PostgreSQL. Published images and packages
            require release approval.
          </p>
          <Link href="/self-host">Self-hosting requirements</Link>
        </details>
        <details>
          <summary>What is the pricing?</summary>
          <p>
            No commercial pricing is published. Billing screens currently demonstrate payment flows
            without a payment gateway. Demo balances cannot fund inference.
          </p>
        </details>
      </section>
      <section className="heimdall-home-final">
        <h2>Give every request a considered route.</h2>
        <div className="heimdall-actions">
          <Link className="heimdall-button" href="/signup">
            Start building
          </Link>
          <Link href="/docs">Explore the documentation</Link>
        </div>
        <p>
          Pre-release software. Configure provider, catalog and classifier readiness before live
          calls.
        </p>
      </section>
      <footer className="heimdall-home-footer">
        <Link className="heimdall-brand" href="/">
          Heimdall
        </Link>
        <nav aria-label="Footer">
          <Link href="/docs">Documentation</Link>
          <Link href="/trust">Trust</Link>
          <Link href="/support">Support</Link>
          <Link href="/status">Status</Link>
          <Link href="/changelog">Changelog</Link>
          <Link href="/legal/privacy">Privacy</Link>
          <Link href="/legal/terms">Terms</Link>
        </nav>
        <ThemeToggle />
      </footer>
    </div>
  );
}

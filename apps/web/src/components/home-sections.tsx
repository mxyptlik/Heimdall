import Link from 'next/link';
import { CodeBlock } from './code-block';
import { loadExample } from '@/lib/examples';
import { ThemeToggle } from './theme-toggle';
import { RoutingStory } from './routing-story';

/*
 * The landing's editorial sections, on Tailwind utilities.
 *
 * Properties that differ across the 900px break are written as **disjoint**
 * `min-[901px]:` / `max-[901px]:` variants rather than a base utility plus an
 * override, because two different utility names that set the same property have no
 * order the markup can rely on. This is the same technique the hero uses.
 *
 * `heimdall-button` is deliberately left as a class: it is a shared component style
 * already defined in `@layer components` for the whole application, and re-expressing
 * it as a one-off utility string here would give the same button two definitions.
 */

/** Every top-level band: 96px of block padding, tightening to 48px, with a rule under it. */
const band = 'border-b border-border min-[901px]:py-24 max-[901px]:py-12';

/** The shared section heading scale. Also applies inside `RoutingStory`. */
const displayHeading =
  'font-display text-[clamp(2.5rem,4.5vw,4.5rem)] font-normal tracking-[-0.035em] max-w-[20ch]';

export function HomeSections() {
  return (
    <div className="mx-auto max-w-[1600px] px-[clamp(20px,5vw,76px)]">
      <section
        className={`${band} grid min-[901px]:grid-cols-[1.3fr_1fr] min-[901px]:gap-20 max-[901px]:grid-cols-[minmax(0,1fr)] max-[901px]:gap-8`}
        aria-label="Application control"
      >
        <p className="text-[1.35rem] max-w-[48ch]">
          Move model choice out of your application code. Set quality, capability, latency and spend
          requirements once, then let Heimdall evaluate the eligible routes for each request.
        </p>
        <div className="self-end">
          <p>Your credentials. Your policy. Your execution.</p>
          <Link href="/product">See how the gateway works</Link>
        </div>
      </section>
      <RoutingStory sectionClassName={band} headingClassName={displayHeading} />
      <section className={`${band}`} aria-labelledby="workloads-heading">
        <h2 id="workloads-heading" className={displayHeading}>
          Built around your work.
        </h2>
        <div className="grid min-[901px]:grid-cols-3 min-[901px]:gap-12 min-[901px]:mt-16 max-[901px]:grid-cols-1 max-[901px]:gap-8 max-[901px]:mt-8">
          <article className="border-t border-border pt-6">
            <h3 className="text-[1.4rem] font-bold">Coding agents</h3>
            <p className="text-muted">
              Choose the model and narrow visible tools while your harness owns the loop and
              execution. Start with the DeepSeek Harness connector.
            </p>
            <Link href="/docs/guides/recipes#deepseek-harness">Connect a coding agent</Link>
          </article>
          <article className="border-t border-border pt-6">
            <h3 className="text-[1.4rem] font-bold">Chat applications</h3>
            <p className="text-muted">
              Route each model invocation under your application&apos;s quality and latency
              requirements. Conversation history stays in your application.
            </p>
            <Link href="/docs/guides/recipes#chat-and-rag">Build a chat integration</Link>
          </article>
          <article className="border-t border-border pt-6">
            <h3 className="text-[1.4rem] font-bold">RAG applications</h3>
            <p className="text-muted">
              Bring the retrieved context. Heimdall considers the assembled request&apos;s capacity
              and routing constraints.
            </p>
            <Link href="/docs/guides/recipes#chat-and-rag">Route a RAG request</Link>
          </article>
        </div>
      </section>
      <section
        className={`${band} grid min-[901px]:grid-cols-[minmax(0,0.8fr)_minmax(0,1.2fr)] min-[901px]:gap-16 max-[901px]:grid-cols-[minmax(0,1fr)] max-[901px]:gap-8 items-start`}
        aria-labelledby="first-request"
      >
        <div>
          <h2 id="first-request" className={displayHeading}>
            Make your first call.
          </h2>
          <p>
            Use Python or TypeScript from your server, or connect an OpenAI-compatible client. Your
            API key stays in your environment.
          </p>
          <Link href="/setup">Installation and integration guides</Link>
          <p className="mt-5 text-[0.75rem] text-muted">
            SDKs are available from source; registry publication is pending. Use your actual policy
            reference.
          </p>
        </div>
        <CodeBlock language="python" code={loadExample('python-first-request.py')} />
      </section>
      <section
        className={`${band} grid min-[901px]:grid-cols-[1fr_1.2fr] min-[901px]:gap-x-20 max-[901px]:grid-cols-[minmax(0,1fr)] max-[901px]:gap-8`}
        aria-labelledby="faq-heading"
      >
        <h2
          id="faq-heading"
          className={`${displayHeading} min-[901px]:row-start-1 min-[901px]:row-span-5 max-[901px]:row-auto`}
        >
          Before you build.
        </h2>
        <details className="border-t border-border py-4 min-[901px]:col-start-2 max-[901px]:col-auto">
          <summary className="min-h-11 py-2 font-semibold">Does Heimdall run my tools?</summary>
          <p className="mt-4 text-muted">
            It selects the allowed tool set. Your application executes tool calls and controls side
            effects.
          </p>
        </details>
        <details className="border-t border-border py-4 min-[901px]:col-start-2 max-[901px]:col-auto">
          <summary className="min-h-11 py-2 font-semibold">Can I bring my own provider?</summary>
          <p className="mt-4 text-muted">
            BYOK is the default. Add a provider connection in your workspace. Platform-funded
            inference needs a separate entitlement; a failed customer connection does not silently
            switch funding sources.
          </p>
        </details>
        <details className="border-t border-border py-4 min-[901px]:col-start-2 max-[901px]:col-auto">
          <summary className="min-h-11 py-2 font-semibold">
            Where does model evidence come from?
          </summary>
          <p className="mt-4 text-muted">
            Profiles combine provider catalog metadata, official capability documentation and
            reviewed workload evaluations. Fixture profiles remain labeled, and public benchmarks
            alone do not establish eligibility.
          </p>
          <Link href="/models">Understand model profiles</Link>
        </details>
        <details className="border-t border-border py-4 min-[901px]:col-start-2 max-[901px]:col-auto">
          <summary className="min-h-11 py-2 font-semibold">Can I self-host?</summary>
          <p className="mt-4 text-muted">
            Build the gateway from the repository with PostgreSQL. Published images and packages
            require release approval.
          </p>
          <Link href="/self-host">Self-hosting requirements</Link>
        </details>
        <details className="border-t border-border py-4 min-[901px]:col-start-2 max-[901px]:col-auto">
          <summary className="min-h-11 py-2 font-semibold">What is the pricing?</summary>
          <p className="mt-4 text-muted">
            No commercial pricing is published. Billing screens currently demonstrate payment flows
            without a payment gateway. Demo balances cannot fund inference.
          </p>
        </details>
      </section>
      <section className={band}>
        <h2 className={displayHeading}>Give every request a considered route.</h2>
        <div className="mt-7 flex flex-wrap items-center gap-3">
          <Link className="heimdall-button" href="/signup">
            Start building
          </Link>
          <Link href="/docs">Explore the documentation</Link>
        </div>
        <p className="mt-8 text-[0.875rem] text-muted">
          Route by policy, not by guesswork. Bring your own provider keys and ship in minutes.
        </p>
      </section>
      <footer className="flex flex-wrap items-start justify-between gap-8 py-12">
        <Link
          className="inline-flex shrink-0 items-center gap-2.5 font-display text-lg tracking-[-0.025em] text-ink no-underline [font-weight:650]"
          href="/"
        >
          Heimdall
        </Link>
        <nav className="flex max-w-[700px] flex-wrap gap-x-8 gap-y-4" aria-label="Footer">
          <Link className="text-[0.8125rem] text-muted no-underline" href="/docs">
            Documentation
          </Link>
          <Link className="text-[0.8125rem] text-muted no-underline" href="/trust">
            Trust
          </Link>
          <Link className="text-[0.8125rem] text-muted no-underline" href="/support">
            Support
          </Link>
          <Link className="text-[0.8125rem] text-muted no-underline" href="/status">
            Status
          </Link>
          <Link className="text-[0.8125rem] text-muted no-underline" href="/changelog">
            Changelog
          </Link>
          <Link className="text-[0.8125rem] text-muted no-underline" href="/legal/privacy">
            Privacy
          </Link>
          <Link className="text-[0.8125rem] text-muted no-underline" href="/legal/terms">
            Terms
          </Link>
        </nav>
        <ThemeToggle />
      </footer>
    </div>
  );
}

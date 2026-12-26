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
          Strong models cost a lot, and much of the work does not need them. Heimdall sits between
          your agent and about 300 models, and picks one that is good enough for the work and costs
          the least.
        </p>
        <div className="self-end">
          <p>Your models. Your limits. A reason for every choice.</p>
          <Link href="/product">See how it works</Link>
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
              Heimdall chooses the model while your agent keeps its loop and its tools. Works with
              Claude Code, Codex, OpenCode and any agent that lets you set a server address.
            </p>
            <Link href="/docs/guides/recipes#coding-agents">Connect a coding agent</Link>
          </article>
          <article className="border-t border-border pt-6">
            <h3 className="text-[1.4rem] font-bold">Chat apps</h3>
            <p className="text-muted">
              A conversation stays on one model until there is a good reason to move. The history
              stays in your application.
            </p>
            <Link href="/docs/guides/recipes#chat-and-rag">Connect a chat app</Link>
          </article>
          <article className="border-t border-border pt-6">
            <h3 className="text-[1.4rem] font-bold">Apps that search documents</h3>
            <p className="text-muted">
              Send the documents you found with the question. Heimdall leaves out models too small
              to read them.
            </p>
            <Link href="/docs/guides/recipes#chat-and-rag">Send documents with a question</Link>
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
            Use the official OpenAI or Anthropic client, or your coding agent. Your API key stays on
            your server.
          </p>
          <Link href="/setup">Installation and integration guides</Link>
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
            No. It only chooses the model. Your application runs its own tools.
          </p>
        </details>
        <details className="border-t border-border py-4 min-[901px]:col-start-2 max-[901px]:col-auto">
          <summary className="min-h-11 py-2 font-semibold">Can I bring my own provider?</summary>
          <p className="mt-4 text-muted">
            Yes. An owner or admin can connect an OpenRouter, OpenCode Go, OpenCode Zen, OpenAI,
            Anthropic, Google AI Studio or Vercel AI Gateway key. With no connection, calls go
            through the OpenRouter account of whoever runs the server, up to your workspace’s cap.
            Once you connect one, your requests go through your connections.
          </p>
          <Link href="/docs/concepts/connections">How connections work</Link>
        </details>
        <details className="border-t border-border py-4 min-[901px]:col-start-2 max-[901px]:col-auto">
          <summary className="min-h-11 py-2 font-semibold">
            How does it know which model is good?
          </summary>
          <p className="mt-4 text-muted">
            From public tests and papers, with prices and abilities from OpenRouter. These are
            estimates, and nothing is measured on your own work yet.
          </p>
          <Link href="/models">What Heimdall knows about models</Link>
        </details>
        <details className="border-t border-border py-4 min-[901px]:col-start-2 max-[901px]:col-auto">
          <summary className="min-h-11 py-2 font-semibold">Can I self-host?</summary>
          <p className="mt-4 text-muted">
            Yes, from the source code. You need PostgreSQL, Node for the website, and an OpenRouter
            key.
          </p>
          <Link href="/self-host">Self-hosting requirements</Link>
        </details>
        <details className="border-t border-border py-4 min-[901px]:col-start-2 max-[901px]:col-auto">
          <summary className="min-h-11 py-2 font-semibold">What is the pricing?</summary>
          <p className="mt-4 text-muted">
            There is none. Heimdall is not sold. You pay your own providers for calls on your
            connections, and whoever runs the server pays OpenRouter for the rest.
          </p>
        </details>
      </section>
      <section className={band}>
        <h2 className={displayHeading}>Try it on your own work.</h2>
        <div className="mt-7 flex flex-wrap items-center gap-3">
          <Link className="heimdall-button" href="/docs/getting-started">
            Start building
          </Link>
          <Link href="/docs">Read the guides</Link>
        </div>
        <p className="mt-8 text-[0.875rem] text-muted">
          An early version. It has not yet been shown to save money on real work.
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
          <Link
            className="inline-flex min-h-6 items-center text-[0.8125rem] text-muted no-underline"
            href="/docs"
          >
            Documentation
          </Link>
          <Link
            className="inline-flex min-h-6 items-center text-[0.8125rem] text-muted no-underline"
            href="/trust"
          >
            Trust
          </Link>
          <Link
            className="inline-flex min-h-6 items-center text-[0.8125rem] text-muted no-underline"
            href="/support"
          >
            Support
          </Link>
          <Link
            className="inline-flex min-h-6 items-center text-[0.8125rem] text-muted no-underline"
            href="/status"
          >
            Status
          </Link>
          <Link
            className="inline-flex min-h-6 items-center text-[0.8125rem] text-muted no-underline"
            href="/changelog"
          >
            Changelog
          </Link>
          <Link
            className="inline-flex min-h-6 items-center text-[0.8125rem] text-muted no-underline"
            href="/legal/privacy"
          >
            Privacy
          </Link>
          <Link
            className="inline-flex min-h-6 items-center text-[0.8125rem] text-muted no-underline"
            href="/legal/terms"
          >
            Terms
          </Link>
        </nav>
        <ThemeToggle />
      </footer>
    </div>
  );
}

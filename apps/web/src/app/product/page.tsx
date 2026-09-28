import { RoutingStory } from '@/components/routing-story';
import Link from 'next/link';
import { SiteChrome } from '@/components/site-chrome';

export const metadata = { title: 'Product', alternates: { canonical: '/product' } };

/**
 * Product page (FE030). Describes what the software does and the exact limits of
 * this build. No savings, latency or certification claim is made, and no
 * commercial price is published.
 */
export default function ProductPage() {
  return (
    <SiteChrome>
      <section className="heimdall-hero">
        <h1>More capable routing. Less guesswork.</h1>
        <p className="heimdall-lede">
          A routing gateway between your application and model providers. It decides which model to
          use and which tools to expose, under a policy you control, and returns the decision with
          its reasons.
        </p>
        <div className="heimdall-notice" role="note">
          Pre-release software. Live calls need a provider connection, an active catalog and a
          policy whose evidence requirements can be met. Check readiness before dispatch.
        </div>
      </section>

      <RoutingStory compact />
      <section className="heimdall-section" aria-labelledby="responsibilities">
        <h2 id="responsibilities">Who does what</h2>
        <table>
          <caption>Responsibility split between your application and Heimdall</caption>
          <thead>
            <tr>
              <th scope="col">Concern</th>
              <th scope="col">Your application</th>
              <th scope="col">Heimdall</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td>Conversation history</td>
              <td>Owns it</td>
              <td>Receives the messages for the request only</td>
            </tr>
            <tr>
              <td>Tool execution</td>
              <td>Executes tools</td>
              <td>Selects which tools to expose</td>
            </tr>
            <tr>
              <td>Model choice</td>
              <td>States the workload and policy</td>
              <td>Selects and records the candidate</td>
            </tr>
            <tr>
              <td>Provider credentials</td>
              <td>Supplies its own (BYOK)</td>
              <td>Stores wrapped, never returns</td>
            </tr>
            <tr>
              <td>Spend authority</td>
              <td>Sets limits in policy</td>
              <td>Enforces them before dispatch</td>
            </tr>
          </tbody>
        </table>
      </section>

      <section className="heimdall-section" aria-labelledby="policy">
        <h2 id="policy">Set the standard. Control the spend.</h2>
        <p>
          A platform baseline sets the outer bounds. A workspace policy can only <em>narrow</em> it
          — a tighter quality floor, a smaller budget, fewer egress regions. An attempt to widen it
          is refused with a reason rather than silently accepted.
        </p>
        <ul>
          <li>Quality: a floor the candidate must meet, checked against measured evidence.</li>
          <li>Latency and reliability: ceilings and minimums the candidate must satisfy.</li>
          <li>Egress: which regions and providers may see the request.</li>
          <li>Budget: a hard cap enforced before dispatch, not after the fact.</li>
        </ul>
      </section>

      <section className="heimdall-section" aria-labelledby="ranking">
        <h2 id="ranking">Find the lowest expected cost that meets the requirements</h2>
        <p>
          Heimdall filters models against hard requirements first. It ranks eligible candidates by
          expected total cost, using the available price and workload evidence. A low price cannot
          override a quality floor, capability requirement or egress rule.
        </p>
        <p>
          Coding-agent requests retain an eligible model during continuing work by default. Chat and
          RAG select per invocation. Your application carries continuity state and can explicitly
          request reconsideration.
        </p>
      </section>

      <section className="heimdall-section" aria-labelledby="evidence">
        <h2 id="evidence">Evidence, not invented scores</h2>
        <p>
          Every model field carries provenance. A declared value from a provider catalog is labelled
          declared; a measured value comes from a held-out evaluation with a recorded sample size; a
          fixture is labelled as a fixture. Unknown stays unknown — it never defaults to zero, and a
          capability is never inferred from a model name.
        </p>
      </section>

      <section className="heimdall-section" aria-labelledby="limits">
        <h2 id="limits">Limits of this build</h2>
        <ul>
          <li>
            The public site is static; the console is the live surface and reports readiness
            honestly rather than implying success.
          </li>
          <li>
            Billing is a demonstration. No payment gateway, no card or bank data, no published
            price.
          </li>
          <li>
            Support notifications are recorded but suppressed until a recipient and sender are
            configured.
          </li>
          <li>Retention is enforced as a read bound; scheduled physical pruning is not claimed.</li>
        </ul>
        <p>
          See the <Link href="/trust">trust page</Link> for the full data-boundary statement.
        </p>
      </section>

      <section className="heimdall-section" aria-labelledby="next">
        <h2 id="next">Next</h2>
        <p>
          <Link href="/setup">Set up your first request</Link>, or read the{' '}
          <Link href="/docs/concepts/routing">routing concept</Link> first.
        </p>
      </section>
    </SiteChrome>
  );
}

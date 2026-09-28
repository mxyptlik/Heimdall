import Link from 'next/link';
import type { ReactNode } from 'react';
import styles from './home-hero.module.css';
import { ScrollSculpture } from './scroll-sculpture';

function Arrow() {
  return (
    <svg
      width="24"
      height="24"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.7"
      aria-hidden="true"
    >
      <path d="M4 12h15M13 5l7 7-7 7" />
    </svg>
  );
}

/** Semantic translation of the founder-approved panoramic composition. */
export function HomeHero({ children }: { children?: ReactNode }) {
  return (
    <div className={styles.stage}>
      <a className="heimdall-sr-only" href="#main">
        Skip to content
      </a>
      <header className={styles.masthead}>
        <Link className={styles.wordmark} href="/">
          Heimdall
        </Link>
        <nav className={styles.navigation} aria-label="Primary">
          <Link className={styles.product} href="/product">
            Product
          </Link>
          <Link className={styles.models} href="/models">
            Models
          </Link>
          <Link className={styles.navDocs} href="/docs">
            Docs
          </Link>
          <Link className={styles.selfHost} href="/self-host">
            Self-host
          </Link>
        </nav>
        <Link className={styles.signIn} href="/signin">
          Sign in
        </Link>
        <Link className={`${styles.navStart} ${styles.primary}`} href="/signup">
          Start building
        </Link>
      </header>
      <main id="main">
        <section className={styles.frame} aria-label="Heimdall model routing">
          <ScrollSculpture className={styles.plate} />
          <div className={styles.content}>
            <h1 className={styles.headline}>
              The right model
              <br />
              for the work.
            </h1>
            <p className={styles.intro}>
              Set the requirements. Heimdall finds an eligible model and handles the call.
            </p>
            <Link className={`${styles.start} ${styles.primary}`} href="/signup">
              Start building <Arrow />
            </Link>
            <Link className={`${styles.docs} ${styles.secondary}`} href="/docs">
              Explore the docs
            </Link>
            <span className={styles.illustrative}>Illustrative routing</span>
            <ol className={styles.sequence} aria-label="Illustrative routing sequence">
              <li className={styles.requirements}>Requirements</li>
              <li className={styles.eligible}>Eligible models</li>
              <li className={styles.response}>Response</li>
            </ol>
            <section className={styles.nextSection} aria-labelledby="control-heading">
              <h2 id="control-heading" className={styles.sectionHeading}>
                Keep control. Route with intent.
              </h2>
              <p className={styles.sectionIntro}>
                Use your provider credentials. Keep your application and tools in your own hands.
              </p>
            </section>
          </div>
        </section>
        {children}
      </main>
    </div>
  );
}

'use client';

import { useEffect, useId, useRef, useState } from 'react';

const stages = [
  {
    label: 'Request',
    title: 'Describe the work.',
    text: 'Send messages, a workload profile and your policy. Add a tool catalog only when the application needs tool selection.',
    evidence: 'Messages + profile + policy',
  },
  {
    label: 'Constraints',
    title: 'Keep the hard requirements.',
    text: 'Capabilities, context capacity and policy requirements remove unsuitable candidates before ranking. A lower price cannot bypass the quality floor.',
    evidence: 'Excluded: missing capability · insufficient evidence',
  },
  {
    label: 'Selection',
    title: 'Choose an eligible route.',
    text: 'Among eligible candidates, rank by expected total cost using price and workload evidence. Continuing coding work retains an eligible model by default.',
    evidence: 'Eligible candidate selected under the policy',
  },
  {
    label: 'Tools',
    title: 'Expose only authorized tools.',
    text: 'When requested, Heimdall narrows the caller’s authorized tool catalog. A chat or RAG request can skip this step. Your application executes tool calls.',
    evidence: 'Optional visibility filter · no tool execution',
  },
  {
    label: 'Response',
    title: 'Return the answer and decision.',
    text: 'Invoke the selected model and return the native decision context. Activity distinguishes the selected and actual candidate, reasons, attempts and cost certainty.',
    evidence: 'Response + reasons + attempt context',
  },
] as const;

/** Deterministic product explanation. Native scrolling; no inference, timers or canvas loop. */
export function RoutingStory({ compact = false }: { compact?: boolean }) {
  const id = useId();
  const listRef = useRef<HTMLOListElement>(null);
  const [stage, setStage] = useState<number | null>(null);
  useEffect(() => {
    if (compact || !window.IntersectionObserver) return;
    const media = window.matchMedia(
      '(min-width: 901px) and (prefers-reduced-motion: no-preference)',
    );
    let observer: IntersectionObserver | undefined;
    function watch() {
      observer?.disconnect();
      setStage(null);
      if (!media.matches) return;
      observer = new IntersectionObserver(
        (entries) => {
          for (const entry of entries)
            if (entry.isIntersecting) setStage(Number((entry.target as HTMLElement).dataset.stage));
        },
        { rootMargin: '-25% 0px -45% 0px', threshold: 0 },
      );
      listRef.current
        ?.querySelectorAll('li[data-stage]')
        .forEach((node) => observer?.observe(node));
    }
    watch();
    media.addEventListener('change', watch);
    return () => {
      observer?.disconnect();
      media.removeEventListener('change', watch);
    };
  }, [compact]);

  const filtered = stage === null || stage >= 1;
  const selected = stage === null || stage >= 2;
  const tools = stage === null || stage >= 3;
  const response = stage === null || stage >= 4;
  return (
    <section
      className={`heimdall-route-experience${compact ? ' heimdall-route-compact' : ''}`}
      aria-labelledby={`${id}-heading`}
    >
      <div className="heimdall-route-sticky" data-stage={stage ?? 'overview'}>
        <h2 id={`${id}-heading`}>A decision you can understand.</h2>
        <div className="heimdall-routing-controls" aria-label="Explore routing stages">
          {stages.map((item, index) => (
            <button
              key={item.label}
              type="button"
              aria-pressed={stage === index}
              onClick={() => setStage(index)}
            >
              {item.label}
            </button>
          ))}
          <button type="button" aria-pressed={stage === null} onClick={() => setStage(null)}>
            All stages
          </button>
        </div>
        <svg
          viewBox="0 0 560 380"
          fill="none"
          aria-hidden="true"
          className="heimdall-routing-geometry"
        >
          <path
            d="M28 190h86M166 190h70M236 190l70-96M236 190h70M236 190l70 96M334 190h70M436 190h82"
            stroke="currentColor"
            strokeWidth="2"
          />
          <circle cx="140" cy="190" r="26" stroke="currentColor" strokeWidth="2" />
          <g className="heimdall-route-candidate" data-excluded={filtered}>
            <circle cx="320" cy="94" r="18" stroke="currentColor" strokeWidth="2" />
            {filtered ? (
              <path d="m310 84 20 20m-20 0 20-20" stroke="currentColor" strokeWidth="2" />
            ) : null}
          </g>
          <circle
            cx="320"
            cy="190"
            r="18"
            fill={selected ? 'var(--accent)' : 'var(--surface)'}
            stroke="currentColor"
            strokeWidth="2"
          />
          <g className="heimdall-route-candidate" data-excluded={filtered}>
            <circle cx="320" cy="286" r="18" stroke="currentColor" strokeWidth="2" />
            {filtered ? (
              <path d="m310 276 20 20m-20 0 20-20" stroke="currentColor" strokeWidth="2" />
            ) : null}
          </g>
          <path
            className="heimdall-route-selection"
            data-visible={selected}
            d="M28 190h264"
            stroke="var(--accent)"
            strokeWidth="5"
            strokeLinecap="round"
            pathLength="1"
          />
          <g className="heimdall-route-tool" data-visible={tools}>
            <rect
              x="402"
              y="172"
              width="34"
              height="36"
              rx="6"
              fill="var(--surface)"
              stroke="currentColor"
              strokeWidth="2"
              strokeDasharray="4 3"
            />
            <path d="m410 190 6 6 11-13" stroke="currentColor" strokeWidth="2" />
          </g>
          <g className="heimdall-route-response" data-visible={response}>
            <path
              className="heimdall-route-response-trace"
              pathLength="1"
              d="M436 190h82"
              stroke="var(--accent)"
              strokeWidth="5"
            />
            <path d="m508 180 10 10-10 10" stroke="var(--accent)" strokeWidth="3" />
          </g>
          <g fill="currentColor" fontSize="16" fontFamily="inherit">
            <text x="28" y="226">
              Request
            </text>
            <text x="96" y="142">
              Constraints
            </text>
            <text x="270" y="234">
              Eligible model
            </text>
            <text x="390" y="246">
              Tools?
            </text>
            <text x="469" y="150">
              Response
            </text>
          </g>
        </svg>
        <p className="heimdall-route-evidence">
          {stage === null
            ? 'Request → constraints → eligible model → optional tools → response and decision'
            : stages[stage]?.evidence}
        </p>
        <p className="heimdall-diagram-caption">
          Illustrative sequence. Not a live route, benchmark or provider call. Tools remain in your
          application’s execution boundary.
        </p>
      </div>
      <ol ref={listRef} className="heimdall-route-stages">
        {stages.map((item, index) => (
          <li key={item.label} data-stage={index} data-active={stage === index}>
            <h3>{item.title}</h3>
            <p>{item.text}</p>
          </li>
        ))}
      </ol>
    </section>
  );
}

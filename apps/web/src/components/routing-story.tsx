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

/*
 * Two class hooks, because this component's surrounding styling is the CALLER's.
 *
 * On the landing it sits inside that page's container, which is what gives its
 * `<section>` the band padding and its `<h2>` the display scale — the old stylesheet
 * expressed that with descendant selectors (`.heimdall-home-sections > section` and
 * `.heimdall-home-sections h2`). Migrating the container to utilities removed the
 * class those selectors needed, so the caller now passes the styling in explicitly.
 * On `/product` the compact story is used outside that container and passes neither,
 * which is why the hooks are props rather than baked in.
 *
 * The state-driven styling stays with the markup: `data-*` attributes are the source
 * of truth for which stage is active, so the utilities read them directly
 * (`data-[visible=false]:`, `group-data-[active=true]:`) rather than duplicating the
 * conditions in JavaScript.
 */

/** Deterministic product explanation. Native scrolling; no inference, timers or canvas loop. */
export function RoutingStory({
  compact = false,
  sectionClassName,
  headingClassName,
}: {
  compact?: boolean;
  sectionClassName?: string;
  headingClassName?: string;
}) {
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

  // Disjoint variants: a base utility plus a `max-` override of a different utility
  // name has no order the markup can rely on.
  const layout = 'grid min-[901px]:grid-cols-[1fr_1fr] max-[901px]:grid-cols-[minmax(0,1fr)]';
  const spacing = compact ? 'gap-12 my-20' : 'min-[901px]:gap-20 max-[901px]:gap-8';
  const sticky = compact
    ? 'static self-start'
    : 'self-start min-[901px]:sticky min-[901px]:top-12 max-[901px]:static';
  const stageItem = compact
    ? 'min-h-0 py-6'
    : 'min-[901px]:min-h-[42vh] min-[901px]:py-12 max-[901px]:min-h-0 max-[901px]:py-8';
  const stageText = 'group border-t border-border';
  const control =
    'min-h-11 cursor-pointer rounded-sm border border-border bg-surface px-3 py-2 text-ink [font:inherit] aria-pressed:border-brand-violet aria-pressed:bg-surface-raised aria-pressed:text-ink';
  // The dimmed state and the fading transition are kept apart, because the selection
  // path gets its `transition` from `route-draw` and two rules setting it would fight.
  const dimOnly = 'data-[visible=false]:opacity-[0.18]';
  const fade = 'transition-opacity duration-[320ms] ease-out';
  const draw = 'route-draw';

  return (
    <section
      className={`${layout} ${spacing} ${sectionClassName ?? ''}`.trim()}
      aria-labelledby={`${id}-heading`}
    >
      <div className={sticky} data-stage={stage ?? 'overview'}>
        <h2 id={`${id}-heading`} className={headingClassName}>
          A decision you can understand.
        </h2>
        <div className="my-6 flex flex-wrap gap-2" aria-label="Explore routing stages">
          {stages.map((item, index) => (
            <button
              key={item.label}
              type="button"
              aria-pressed={stage === index}
              onClick={() => setStage(index)}
              className={control}
            >
              {item.label}
            </button>
          ))}
          <button
            type="button"
            aria-pressed={stage === null}
            onClick={() => setStage(null)}
            className={control}
          >
            All stages
          </button>
        </div>
        <svg
          viewBox="0 0 560 380"
          fill="none"
          aria-hidden="true"
          className="h-auto w-full max-w-[500px] text-brand-violet"
        >
          <path
            d="M28 190h86M166 190h70M236 190l70-96M236 190h70M236 190l70 96M334 190h70M436 190h82"
            stroke="currentColor"
            strokeWidth="2"
          />
          <circle cx="140" cy="190" r="26" stroke="currentColor" strokeWidth="2" />
          <g
            className="motion-safe:transition-opacity motion-safe:duration-[240ms] motion-safe:ease-out data-[excluded=true]:opacity-[0.45]"
            data-excluded={filtered}
          >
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
          <g
            className="motion-safe:transition-opacity motion-safe:duration-[240ms] motion-safe:ease-out data-[excluded=true]:opacity-[0.45]"
            data-excluded={filtered}
          >
            <circle cx="320" cy="286" r="18" stroke="currentColor" strokeWidth="2" />
            {filtered ? (
              <path d="m310 276 20 20m-20 0 20-20" stroke="currentColor" strokeWidth="2" />
            ) : null}
          </g>
          <path
            className={`${draw} ${dimOnly} data-[visible=false]:[stroke-dashoffset:1]`}
            data-part="selection"
            data-visible={selected}
            d="M28 190h264"
            stroke="var(--accent)"
            strokeWidth="5"
            strokeLinecap="round"
            pathLength="1"
          />
          <g className={`${fade} ${dimOnly}`} data-part="tools" data-visible={tools}>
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
          <g className={`group ${fade} ${dimOnly}`} data-part="response" data-visible={response}>
            <path
              className={`${draw} group-data-[visible=false]:[stroke-dashoffset:1]`}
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
        <p className="min-h-[3em] font-semibold">
          {stage === null
            ? 'Request → constraints → eligible model → optional tools → response and decision'
            : stages[stage]?.evidence}
        </p>
        <p className="mt-5 text-[0.75rem] text-muted">
          Illustrative sequence. Not a live route, benchmark or provider call. Tools remain in your
          application’s execution boundary.
        </p>
      </div>
      <ol ref={listRef} className="m-0 list-none p-0">
        {stages.map((item, index) => (
          <li
            key={item.label}
            data-stage={index}
            data-active={stage === index}
            className={`${stageText} ${stageItem}`}
          >
            <h3 className="text-[1.7rem] font-bold group-data-[active=true]:underline group-data-[active=true]:decoration-brand-violet group-data-[active=true]:underline-offset-[0.25em]">
              {item.title}
            </h3>
            <p className="text-[1.125rem]">{item.text}</p>
          </li>
        ))}
      </ol>
    </section>
  );
}

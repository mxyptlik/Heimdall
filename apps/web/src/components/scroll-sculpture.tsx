'use client';

import { useEffect, useRef } from 'react';

/** Public-only progressive enhancement. The approved still is also the SSR fallback. */
export function ScrollSculpture({ className }: { className?: string }) {
  const image = useRef<HTMLImageElement>(null);
  useEffect(() => {
    const node = image.current;
    if (!node) return;
    // Supporting browsers keep the compositor-owned CSS timeline.
    if (window.CSS?.supports('animation-timeline: scroll()')) return;
    const preference = window.matchMedia(
      '(min-width: 901px) and (prefers-reduced-motion: no-preference)',
    );
    let frame = 0;
    let visible = true;
    function update() {
      frame = 0;
      if (!node || !preference.matches || document.hidden || !visible) return;
      const section = node.parentElement;
      if (!section) return;
      const progress = Math.min(
        1,
        Math.max(0, -section.getBoundingClientRect().top / (window.innerHeight * 0.75)),
      );
      node.style.transform = `translateY(${-progress * section.clientWidth * 0.02}px) scale(${1 - progress * 0.03})`;
    }
    function schedule() {
      if (preference.matches && !document.hidden && visible && !frame)
        frame = window.requestAnimationFrame(update);
    }
    function reset() {
      if (frame) window.cancelAnimationFrame(frame);
      frame = 0;
      node?.style.removeProperty('transform');
      schedule();
    }
    const observer = window.IntersectionObserver
      ? new IntersectionObserver(([entry]) => {
          visible = entry?.isIntersecting ?? false;
          schedule();
        })
      : undefined;
    observer?.observe(node);
    window.addEventListener('scroll', schedule, { passive: true });
    window.addEventListener('resize', schedule);
    document.addEventListener('visibilitychange', schedule);
    preference.addEventListener('change', reset);
    schedule();
    return () => {
      observer?.disconnect();
      window.removeEventListener('scroll', schedule);
      window.removeEventListener('resize', schedule);
      document.removeEventListener('visibilitychange', schedule);
      preference.removeEventListener('change', reset);
      if (frame) window.cancelAnimationFrame(frame);
      node.style.removeProperty('transform');
    };
  }, []);
  return (
    <img
      ref={image}
      className={className}
      src="/illustrations/redesign/routing-plate.png"
      width={2193}
      height={717}
      style={{ maxWidth: '100%' }}
      alt=""
      aria-hidden="true"
      fetchPriority="high"
    />
  );
}

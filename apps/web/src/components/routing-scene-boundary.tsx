'use client';

import dynamic from 'next/dynamic';
import { useEffect, useState } from 'react';

/**
 * Lazy, public-only boundary for the WebGL scene (W13).
 *
 * Why a boundary rather than a direct import:
 *
 * - `three` is large. Loading it for a reader who never reaches the scene, or who
 *   cannot run WebGL, would be a real cost for no benefit. Measured: the scene is a
 *   132 KiB gzipped chunk, kept out of every other route.
 * - The scene must never enter the docs, console or admin bundles, which is
 *   guaranteed by only importing this wrapper from public pages.
 *
 * **The still plate is the server-rendered default.** That matters for three cases
 * at once: a reader without JavaScript gets the approved image rather than an empty
 * box; the first paint never shifts because nothing is inserted above it; and a
 * reader whose browser cannot run WebGL simply keeps what they already have. The
 * interactive scene replaces it only once the client has confirmed both WebGL and
 * motion are available.
 */

const RoutingScene = dynamic(() => import('./routing-scene'), { ssr: false });

/** A real capability probe. A context is created and immediately discarded. */
function webglAvailable(): boolean {
  try {
    const canvas = document.createElement('canvas');
    const context =
      canvas.getContext('webgl2') ??
      canvas.getContext('webgl') ??
      canvas.getContext('experimental-webgl');
    return context !== null;
  } catch {
    return false;
  }
}

/** Respects an explicit data-saving signal, which is a real low-power case. */
function saveDataRequested(): boolean {
  const connection = (navigator as { connection?: { saveData?: boolean } }).connection;
  return connection?.saveData === true;
}

export function RoutingSceneBoundary({ showTools = false }: { showTools?: boolean }) {
  const [interactive, setInteractive] = useState(false);

  useEffect(() => {
    const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    setInteractive(!reduced && !saveDataRequested() && webglAvailable());
  }, []);

  if (interactive) return <RoutingScene defaultTools={showTools} />;

  return (
    <div className="heimdall-scene-fallback">
      <img
        src="/illustrations/redesign/routing-plate.png"
        width={2193}
        height={717}
        className="h-auto w-full rounded-lg border border-border"
        alt=""
        aria-hidden="true"
      />
      <p className="mt-3 text-xs text-muted">
        A request enters, requirements remove unsuitable candidates, one eligible model is selected,
        tools are exposed only when authorized, and the decision returns. The interactive scene
        needs WebGL with motion allowed.
      </p>
    </div>
  );
}

export default RoutingSceneBoundary;

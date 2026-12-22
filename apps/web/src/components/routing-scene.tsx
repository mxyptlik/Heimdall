'use client';

import { useEffect, useRef, useState } from 'react';
import * as THREE from 'three';

/**
 * The Heimdall routing scene (W12).
 *
 * A real WebGL scene written against **three directly**, with no react-three-fiber.
 * That choice was made on measured evidence, not preference: the R3F version of this
 * same scene produced a 899 KB chunk (237 KB gzipped), while three alone stays far
 * inside the budget. The scene is a handful of meshes and one render call, so the
 * reconciler earned nothing here and cost real bytes.
 *
 * The scene expresses the routing process physically:
 *
 *   request signal → constraint aperture removes unsuitable candidates →
 *   one eligible model is selected → an optional authorized-tool branch appears →
 *   the decision returns.
 *
 * Constraints deliberately honoured:
 *
 * - **All geometry is generated in code.** No `.glb`, no texture file, no runtime
 *   fetch, so the scene cannot break on a CDN and carries no third-party asset.
 * - **Rendering is on demand.** A frame is drawn when the stage changes, on resize
 *   and while a transition settles — never on a permanent 60fps loop. The loop stops
 *   entirely when the tab is hidden.
 * - **Full disposal.** Geometries, materials and the renderer are released on
 *   unmount, so repeated navigation cannot leak a context.
 */

export const SCENE_STAGES = ['request', 'constraints', 'selection', 'tools', 'response'] as const;
export type SceneStage = (typeof SCENE_STAGES)[number];

const STAGE_LABELS: Record<SceneStage, string> = {
  request: 'Request',
  constraints: 'Constraints',
  selection: 'Selection',
  tools: 'Tools',
  response: 'Response',
};

/** Palette, read from the approved tokens rather than invented. */
const ORANGE = '#ed652f';
const VIOLET = '#7460a8';
const ACCENT = '#ad3d18';
const STONE = '#d6cfc5';
const STONE_DARK = '#66615b';

/** Candidate positions on the bench. Deterministic, so the scene is reproducible. */
const CANDIDATES: readonly { id: string; x: number; excluded: boolean }[] = [
  { id: 'a', x: -1.6, excluded: true },
  { id: 'b', x: -0.8, excluded: true },
  { id: 'c', x: 0, excluded: false },
  { id: 'd', x: 0.8, excluded: true },
  { id: 'e', x: 1.6, excluded: true },
];

function stageIndex(stage: SceneStage): number {
  return SCENE_STAGES.indexOf(stage);
}

interface SceneHandles {
  readonly render: (stage: SceneStage, showTools: boolean, animate: boolean) => void;
  readonly dispose: () => void;
}

/** Build the scene once. Returns render and dispose handles; nothing global. */
function buildScene(container: HTMLDivElement): SceneHandles | null {
  let renderer: THREE.WebGLRenderer;
  try {
    renderer = new THREE.WebGLRenderer({ antialias: true, powerPreference: 'high-performance' });
  } catch {
    return null;
  }

  // Device pixel ratio is capped: a 3x display would otherwise triple the fragment
  // work for no visible gain on a soft-shaded scene.
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  renderer.setSize(container.clientWidth, container.clientHeight, false);
  renderer.domElement.setAttribute('aria-hidden', 'true');
  renderer.domElement.style.display = 'block';
  renderer.domElement.style.width = '100%';
  renderer.domElement.style.height = '100%';
  container.appendChild(renderer.domElement);

  const scene = new THREE.Scene();
  scene.background = new THREE.Color('#f2eee7');

  const camera = new THREE.PerspectiveCamera(
    38,
    Math.max(container.clientWidth, 1) / Math.max(container.clientHeight, 1),
    0.1,
    50,
  );
  camera.position.set(0, 2.6, 4.4);
  camera.lookAt(0, 0.4, 0.4);

  scene.add(new THREE.AmbientLight(0xffffff, 0.85));
  const key = new THREE.DirectionalLight(0xffffff, 1.5);
  key.position.set(4, 6, 5);
  scene.add(key);
  const fill = new THREE.DirectionalLight(new THREE.Color(VIOLET), 0.4);
  fill.position.set(-5, 3, -4);
  scene.add(fill);

  // Everything created below is collected here and released together.
  const geometries: THREE.BufferGeometry[] = [];
  const materials: THREE.Material[] = [];
  const track = <T extends THREE.BufferGeometry>(geometry: T): T => {
    geometries.push(geometry);
    return geometry;
  };
  const trackMaterial = <T extends THREE.Material>(material: T): T => {
    materials.push(material);
    return material;
  };

  // Bench.
  const bench = new THREE.Mesh(
    track(new THREE.PlaneGeometry(9, 4)),
    trackMaterial(new THREE.MeshStandardMaterial({ color: '#f2eee7', roughness: 0.95 })),
  );
  bench.rotation.x = -Math.PI / 2;
  scene.add(bench);

  for (const z of [-1.85, 1.85]) {
    const rail = new THREE.Mesh(
      track(new THREE.BoxGeometry(9, 0.12, 0.08)),
      trackMaterial(new THREE.MeshStandardMaterial({ color: '#d9d2c8', roughness: 0.9 })),
    );
    rail.position.set(0, 0.06, z);
    scene.add(rail);
  }

  // Candidate nodes.
  const candidateGeometry = track(new THREE.IcosahedronGeometry(0.2, 0));
  const candidateMaterial = trackMaterial(
    new THREE.MeshStandardMaterial({ color: STONE, roughness: 0.8, metalness: 0.05 }),
  );
  const excludedMaterial = trackMaterial(
    new THREE.MeshStandardMaterial({
      color: STONE_DARK,
      roughness: 0.95,
      transparent: true,
      opacity: 0.35,
    }),
  );
  const selectedMaterial = trackMaterial(
    new THREE.MeshStandardMaterial({
      color: VIOLET,
      roughness: 0.35,
      metalness: 0.2,
      emissive: new THREE.Color(VIOLET),
      emissiveIntensity: 0.25,
    }),
  );
  const candidateMeshes = CANDIDATES.map((candidate) => {
    const mesh = new THREE.Mesh(candidateGeometry, candidateMaterial);
    mesh.position.set(candidate.x, 0.32, 0.5);
    scene.add(mesh);
    return { candidate, mesh };
  });

  // Constraint aperture.
  const apertureMaterial = trackMaterial(
    new THREE.MeshStandardMaterial({
      color: VIOLET,
      roughness: 0.4,
      metalness: 0.3,
      emissive: new THREE.Color(VIOLET),
      emissiveIntensity: 0.05,
    }),
  );
  const aperture = new THREE.Mesh(
    track(new THREE.TorusGeometry(0.42, 0.035, 12, 40)),
    apertureMaterial,
  );
  aperture.position.set(-0.4, 0.55, 0.5);
  aperture.rotation.y = Math.PI / 2;
  scene.add(aperture);

  // Selection marker.
  const selectionMarker = new THREE.Mesh(
    track(new THREE.TorusGeometry(0.3, 0.02, 10, 32)),
    trackMaterial(
      new THREE.MeshStandardMaterial({
        color: ACCENT,
        emissive: new THREE.Color(ACCENT),
        emissiveIntensity: 0.4,
      }),
    ),
  );
  selectionMarker.position.set(0, 0.32, 0.5);
  selectionMarker.visible = false;
  scene.add(selectionMarker);

  // Optional authorized-tool branch.
  const branch = new THREE.Group();
  const branchRail = new THREE.Mesh(
    track(new THREE.BoxGeometry(1.1, 0.05, 0.05)),
    trackMaterial(
      new THREE.MeshStandardMaterial({
        color: ORANGE,
        emissive: new THREE.Color(ORANGE),
        emissiveIntensity: 0.3,
      }),
    ),
  );
  branchRail.position.set(0.9, 0.16, 1.35);
  branchRail.rotation.z = -0.4;
  branch.add(branchRail);
  const branchNode = new THREE.Mesh(
    track(new THREE.BoxGeometry(0.22, 0.22, 0.22)),
    trackMaterial(new THREE.MeshStandardMaterial({ color: ORANGE, roughness: 0.5 })),
  );
  branchNode.position.set(1.5, 0.3, 1.35);
  branch.add(branchNode);
  branch.visible = false;
  scene.add(branch);

  // The signal.
  const signal = new THREE.Mesh(
    track(new THREE.SphereGeometry(0.09, 16, 16)),
    trackMaterial(
      new THREE.MeshStandardMaterial({
        color: ORANGE,
        emissive: new THREE.Color(ORANGE),
        emissiveIntensity: 0.6,
      }),
    ),
  );
  signal.position.set(-3, 0.55, 0.5);
  scene.add(signal);

  const clock = new THREE.Clock();
  let frame = 0;
  let settleFrames = 0;

  /** Draw the current stage. Animation is optional and always short-lived. */
  function render(stage: SceneStage, showTools: boolean, animate: boolean): void {
    const progress = stageIndex(stage) / (SCENE_STAGES.length - 1);
    const t = clock.getElapsedTime();

    signal.position.x = -3 + progress * 3;
    signal.position.y = 0.55 + (animate ? Math.sin(t * 2) * 0.02 : 0);
    apertureMaterial.emissiveIntensity = progress >= 0.25 ? 0.35 : 0.05;
    aperture.rotation.z = animate ? t * 0.15 : 0;

    const pastSelection = progress >= 0.5;
    selectionMarker.visible = pastSelection;
    selectionMarker.scale.setScalar(pastSelection ? 1.25 : 1);
    branch.visible = showTools && progress >= 0.75;

    for (const { candidate, mesh } of candidateMeshes) {
      const dim = candidate.excluded && progress >= 0.25;
      const isSelected = !candidate.excluded && pastSelection;
      mesh.material = isSelected ? selectedMaterial : dim ? excludedMaterial : candidateMaterial;
    }

    renderer.render(scene, camera);
  }

  // An animation tick is used only while a transition settles, then stops. There is
  // no permanent 60fps loop.
  function tick(): void {
    frame = 0;
    if (document.hidden || settleFrames <= 0) return;
    settleFrames -= 1;
    render(currentStage, currentTools, true);
    frame = window.requestAnimationFrame(tick);
  }

  let currentStage: SceneStage = 'request';
  let currentTools = false;

  const resizeObserver = new ResizeObserver(() => {
    const width = Math.max(container.clientWidth, 1);
    const height = Math.max(container.clientHeight, 1);
    renderer.setSize(width, height, false);
    camera.aspect = width / height;
    camera.updateProjectionMatrix();
    render(currentStage, currentTools, false);
  });
  resizeObserver.observe(container);

  return {
    render(stage, showTools, animate) {
      currentStage = stage;
      currentTools = showTools;
      render(stage, showTools, animate);
      if (animate && frame === 0 && !document.hidden) {
        settleFrames = 40;
        frame = window.requestAnimationFrame(tick);
      }
    },
    dispose() {
      if (frame !== 0) window.cancelAnimationFrame(frame);
      frame = 0;
      resizeObserver.disconnect();
      for (const geometry of geometries) geometry.dispose();
      for (const material of materials) material.dispose();
      renderer.dispose();
      if (renderer.domElement.parentNode === container) container.removeChild(renderer.domElement);
    },
  };
}

/**
 * Scene host: owns the stage state, the accessibility story and the canvas.
 *
 * The canvas is decorative to assistive technology. The stage buttons are real
 * buttons, the current stage is announced, and the same narrative exists as prose in
 * `routing-story` beside it, so the scene is never the only way to learn the story.
 */
export function RoutingScene({ defaultTools = false }: { defaultTools?: boolean }) {
  const host = useRef<HTMLDivElement>(null);
  const handles = useRef<SceneHandles | null>(null);
  const [stage, setStage] = useState<SceneStage>('request');
  const [showTools, setShowTools] = useState(defaultTools);
  const [status, setStatus] = useState<'starting' | 'ready' | 'lost' | 'unavailable'>('starting');

  // Build once. The scene does not depend on React state, so it must not be rebuilt
  // on every stage change.
  useEffect(() => {
    const container = host.current;
    if (container === null) return;
    const built = buildScene(container);
    if (built === null) {
      setStatus('unavailable');
      return;
    }
    handles.current = built;
    setStatus('ready');

    // A lost context is reported rather than silently rendering nothing.
    const onLost = (event: Event) => {
      event.preventDefault();
      setStatus('lost');
    };
    container.addEventListener('webglcontextlost', onLost, true);
    return () => {
      container.removeEventListener('webglcontextlost', onLost, true);
      built.dispose();
      handles.current = null;
    };
  }, []);

  // Repaint on stage change, and only animate when motion is allowed.
  useEffect(() => {
    if (status !== 'ready') return;
    const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    handles.current?.render(stage, showTools, !reduced);
  }, [stage, showTools, status]);

  return (
    <div className="heimdall-scene">
      <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Routing stages">
        {SCENE_STAGES.map((value) => (
          <button
            key={value}
            type="button"
            onClick={() => setStage(value)}
            aria-pressed={stage === value}
            className={
              'min-h-11 cursor-pointer rounded-sm border px-3 py-2 text-sm ' +
              (stage === value
                ? 'border-accent bg-accent font-semibold text-on-accent'
                : 'border-border bg-transparent text-ink hover:bg-surface')
            }
          >
            {STAGE_LABELS[value]}
          </button>
        ))}
        <button
          type="button"
          onClick={() => setShowTools((value) => !value)}
          aria-pressed={showTools}
          className={
            'min-h-11 cursor-pointer rounded-sm border px-3 py-2 text-sm ' +
            (showTools
              ? 'border-brand-violet bg-status-positive-bg font-semibold'
              : 'border-border bg-transparent text-muted')
          }
        >
          Tool branch {showTools ? 'shown' : 'hidden'}
        </button>
      </div>

      <p className="mt-3 text-sm" role="status" aria-live="polite">
        Stage {stageIndex(stage) + 1} of {SCENE_STAGES.length}:{' '}
        <strong>{STAGE_LABELS[stage]}</strong>
        {stage === 'tools' && !showTools
          ? ' — no tool selection in this request, so the branch stays hidden.'
          : ''}
      </p>

      <div className="relative mt-4 min-h-[300px] overflow-hidden rounded-lg border border-border bg-[#f2eee7]">
        <div ref={host} className="h-[300px] w-full" />
        {status === 'starting' ? (
          <p
            className="absolute inset-0 grid place-items-center bg-surface-sunken text-sm"
            role="status"
          >
            Preparing the routing scene…
          </p>
        ) : null}
        {status === 'lost' || status === 'unavailable' ? (
          <p
            className="absolute inset-0 grid place-items-center bg-surface-sunken p-6 text-center text-sm"
            role="status"
          >
            {status === 'lost'
              ? 'The graphics context was lost. Reload to restore the scene; the stages above still describe the path.'
              : 'This browser cannot render the interactive scene. The stages above describe the same path.'}
          </p>
        ) : null}
      </div>

      <p className="mt-3 text-xs text-muted">
        Illustrative demonstration. No prompt leaves this page, no provider is called and no tool is
        executed.
      </p>
    </div>
  );
}

export default RoutingScene;

# Design brief and WebGL scene specification (W03)

Date: 2026-09-28. Status: **W03 deliverable**. Two parts: the video-informed docs
and public composition, and the specification the W11/W12 WebGL scene must satisfy.

The attached video is treated as a **mockup of a desktop landing page in a design
editor**, not as docs implementation evidence. Its timestamped audit is
[docs-video-reference-audit-2026-09-28.md](docs-video-reference-audit-2026-09-28.md).

## 1. Video-to-Heimdall translation (timestamped)

| Video time | What the video shows                                                                                                        | What Heimdall takes                                                                                             | What Heimdall refuses                                                      |
| ---------- | --------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------- |
| 2–3 s      | Dark field, faint concentric arcs, warm orange glow, narrow top nav with wordmark                                           | Ample opening space; one restrained optical accent; the existing warm stone/orange/violet identity              | The **green** palette (explicitly rejected by the founder)                 |
| 4–5 s      | Wide two-column hero: large light headline left, accent marker, muted body, strong primary action; code editor begins right | A real docs landing: left explanation and first-success CTA, right **real** code sample in an editor-like frame | The video's headline, copy and proprietary mock editor chrome              |
| 8–12 s     | Right-hand file tree and syntax-coloured code/diff lines fill in sequentially                                               | Syntax colour, language tabs, copy, install and response/error state; a short orienting reveal                  | A reveal that delays access; anything that hides code under motion         |
| 13–16 s    | Small status pill over the editor, floating review card, small credibility logos                                            | A quiet status line reporting **real** docs context (chosen language, actual SDK availability)                  | Invented agents, results, testimonials, customers or a fake review control |

**Prohibited reuse:** the video's logo, wording, mock code, palette and claims. Only
composition and pacing transfer.

## 2. Docs landing composition

Two columns on `min-width: 900px`, stacked below.

```
┌────────────────────────────────────────────┬──────────────────────────────┐
│ eyebrow: real SDK availability             │ ┌ editor frame ────────────┐  │
│ H1  (editorial display type)               │ │ language tabs            │  │
│ lede: what routing does, plainly           │ │ syntax-coloured example  │  │
│ [ First request → ]  [ Read the docs ]     │ │ copy control             │  │
│                                            │ └──────────────────────────┘  │
│ quiet status: "Python 1.0.0 · not yet      │   install line               │
│ published to PyPI"                         │   expected response          │
└────────────────────────────────────────────┴──────────────────────────────┘
```

Rules:

- The code panel is **real** code from the authored example source (W06/W08), never
  a mock editor.
- The status line states a **verifiable** fact (language, package publication
  status). No activity, agent or benchmark fiction.
- The reveal is an optional CSS transition that is **absent** under
  `prefers-reduced-motion` and when JavaScript is off; code is visible immediately
  in the SSR HTML.

## 3. Docs article composition

```
┌ sidebar ─────┬ reading column ────────────┬ outline ──────┐
│ nav groups   │ H1 + description           │ on this page  │
│ search       │ prose, code, tables        │ anchors       │
│ (public only)│ prev / next                │               │
└──────────────┴────────────────────────────┴───────────────┘
```

- Sidebar groups come from the real `content/docs` layout (already implemented).
- Search indexes **public** documents only; private docs stay excluded.
- Outline anchors are the authored headings.
- Reading column is bounded (`~72ch`); code and tables scroll inside their own
  container so the page never overflows horizontally.
- Mobile: sidebar and outline collapse behind disclosures; the article stays first.

## 4. Palette and type (from the approved tokens, not invented)

| Role                      | Light     | Dark         |
| ------------------------- | --------- | ------------ |
| canvas                    | `#f6f4f0` | `#1c1917`    |
| surface                   | `#fffdfa` | `#24211e`    |
| ink                       | `#292724` | `#f5efe7`    |
| muted                     | `#66615b` | (muted dark) |
| accent (accessible)       | `#ad3d18` | `#ffa879`    |
| brand orange (decorative) | `#ed652f` | —            |
| brand violet              | `#7460a8` | —            |
| focus ring                | `#6c459b` | —            |

Status: positive uses violet (`#594080`/`#eee7f8`), caution amber
(`#75430f`/`#f8ecd5`), danger red (`#972c30`/`#f9e4e3`) — each paired with text or
an icon, never colour alone.

Type: Playfair Display (display) and Biryani (body/UI) are **locally licensed and
self-hosted** via `next/font/local`; code uses the system monospace stack. No WOFF2
conversion is claimed and no external font request is made.

## 5. Public WebGL scene specification

This is the contract W11 evaluates candidates against and W12 implements.

### 5.1 Storyboard (five stages, deterministic)

| Stage                   | Story                                                              | What must be visible                                                                                                            |
| ----------------------- | ------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------- |
| 1 · Request             | A signal enters the bench                                          | A single travelling element entering from the left along a defined path                                                         |
| 2 · Constraints         | Requirements **remove** unsuitable candidates                      | Several candidate nodes visibly excluded, each with a distinguishable reason class; the excluded ones do not reach the aperture |
| 3 · Selection           | One eligible model is chosen                                       | Exactly one candidate passes the aperture and resolves to a highlighted node                                                    |
| 4 · Tools (conditional) | An authorized-tool branch becomes visible **only when applicable** | A secondary branch appears when the request carries a tool selection; absent otherwise                                          |
| 5 · Response            | Decision context returns                                           | The signal returns along a visible path carrying the decision                                                                   |

Label the whole scene: **"Illustrative demonstration — not live routing."**

### 5.2 Stage-to-geometry map

| Stage               | Geometry                                                              | Material / treatment                                                |
| ------------------- | --------------------------------------------------------------------- | ------------------------------------------------------------------- |
| Bench               | A plane + low rails (source-controlled `BoxGeometry`/`PlaneGeometry`) | Warm stone `MeshStandardMaterial`, roughness high, no texture files |
| Signal              | Small sphere or capsule, instanced                                    | Emissive orange `#ed652f`, tone-mapped                              |
| Candidate nodes     | Instanced small polyhedra in a row                                    | Neutral stone; excluded ones dim and desaturate                     |
| Constraint aperture | A ring or slot the signal must pass                                   | Violet `#7460a8` accent, `MeshPhysicalMaterial`                     |
| Selected node       | One node promoted                                                     | Brighter, slight scale-up, violet rim                               |
| Tool branch         | A short secondary rail                                                | Amber, appears only when `hasToolSelection`                         |
| Return path         | A curved line (source-controlled `TubeGeometry` or `Line`)            | Accent `#ad3d18`                                                    |

All geometry is **generated in code**. No `.glb`, `.png` or remote fetch at runtime.

### 5.3 Camera and interaction

- Orthographic or a long-lens perspective camera, fixed framing; the sculpture
  rotates within a bounded range rather than the camera flying.
- **Scroll** drives stage progression when the section is in view, without
  hijacking: native scroll speed is unchanged and the page scrolls normally.
- **Explicit stage controls** (buttons) let the user jump to any stage and return to
  overview — keyboard reachable, touch sized ≥44px, pointer operable.
- Pointer drag adds a small parallax offset only; it never gates progress.

### 5.4 Mobile behavior

- Below 900px: **no sticky scene**. The narrative stacks and the approved still
  plate is shown instead of the canvas, matching the existing brand rule.
- If the canvas is shown on a tablet, DPR is capped and the stage count is reduced
  to the essential three (request → selection → response).

### 5.5 Performance budget

| Bound                 | Limit                                                                                                                     |
| --------------------- | ------------------------------------------------------------------------------------------------------------------------- |
| Device pixel ratio    | `min(devicePixelRatio, 2)`, and `1.5` on mobile                                                                           |
| Draw calls            | ≤ 24                                                                                                                      |
| Triangle budget       | ≤ 40k                                                                                                                     |
| Texture files         | **0**                                                                                                                     |
| Shader passes         | 1 (no post-processing chain)                                                                                              |
| Render loop           | **On-demand**: render on stage change, resize, or while an interaction settles; pause when offscreen or `document.hidden` |
| Public-route JS delta | ≤ 150 KiB gzipped for the lazy chunk; must not enter docs/console/admin bundles                                           |

### 5.6 Fallback states (each must be real)

| Condition             | Behavior                                                                                      |
| --------------------- | --------------------------------------------------------------------------------------------- |
| No WebGL / WebGL2     | Show the approved still plate; adjacent prose carries the meaning                             |
| Context lost          | Show the plate, log a redacted event, attempt one restore, and stay usable if restore fails   |
| Reduced motion        | Show the plate or a stepwise state change with no spatial travel; stage controls still work   |
| No JavaScript         | SSR HTML shows the plate plus the full stage prose (this is `routing-story`, already present) |
| Low power / save-data | Do not initialise the canvas; show the plate                                                  |
| Asset/network failure | No runtime asset fetch exists; a shader compile failure falls back to the plate               |

### 5.7 Accessibility

- The `<canvas>` is **decorative to assistive tech**; adjacent `routing-story` prose
  is the equivalent.
- Stage controls are real `<button>` elements with visible labels; state changes are
  announced through an `aria-live` region.
- Headings, body and buttons stay in HTML, outside the canvas.
- Focus is never trapped in the canvas.

## 6. Motion storyboard

| Element                 | Motion                                         | Reduced motion                      |
| ----------------------- | ---------------------------------------------- | ----------------------------------- |
| Docs landing code panel | Short opacity/translate reveal, ≤ 300 ms, once | No motion; code visible immediately |
| Public scroll sculpture | Bounded translate/scale linked to scroll       | Removed; static plate               |
| WebGL signal            | Travels between stages                         | Instant stage change, no travel     |
| Console/docs            | **No** entrance choreography                   | —                                   |

## 7. Boundaries restated for implementation

- No tool execution, no inference, no analytics from the scene.
- No fabricated latency, benchmark, price or activity figure.
- No green identity.
- The static plate is the fallback and is **not** deleted.
- Docs/console/admin bundles must not import graphics code.

# Heimdall optical identity

Updated 2026-09-27. Founder-approved world: Precision optical bench; approved composition: centered panoramic bench. This replaces the original green identity. Visual approval covers the composition, not production release, legal approval or trademark clearance.

## Mark and lettering

The original optical H is two uprights and a crossbar intersected by a lens circle. exports/mark-light.svg uses burnt orange on warm paper; mark-dark.svg uses lighter orange on dark ink. Mono and white variants serve restricted reproduction. Wordmark SVGs contain actual outlined Playfair Display lettering, generated from the locally licensed font by design/scripts/build-optical-brand.py. They do not depend on installed fonts or editable SVG text.

Keep aspect ratio. Leave at least 12 SVG units around the mark. Use the favicon for tiny sizes, the full mark at 32 px or larger and the wordmark at 144 px or larger. Do not add glow, rotate, stretch or return to green. The HTML brand component uses the same geometry and local display font; navigation remains semantic.

## Type and color

Playfair Display supplies expressive headlines; Biryani supplies readable body/UI text. Code uses the system monospace stack. Actual TTFs and SIL Open Font License notices are in apps/web/src/fonts; source URLs, snapshot date and hashes are retained in sources.json. No WOFF2 conversion is claimed. next/font/local prevents external font requests at build and runtime.

Canonical tokens: design/tokens/heimdall.css and its JSON companion. Light canvas #f6f4f0, surface #fffdfa, ink #292724, muted #66615b, accessible orange #ad3d18. Decorative orange #ed652f is not the default small-text color. Dark canvas #1c1917, surface #24211e, text #f5efe7, accent #ffa879. Violet, amber and red indicate positive, caution and error states, paired with text/icon. Focus/form boundaries remain visible.

Public pages use editorial type, open sections and one sculptural focal sequence. Docs use navigation, a bounded reading column, real headings and code blocks. Console/admin use denser controls, tables and task hierarchy. Do not wrap every paragraph in a rounded card.

## Sculpture and motion

The shipping native-alpha sculpture is apps/web/assets/plates/routing-plate.png; the served mirror is apps/web/public/illustrations/redesign/routing-plate.png. Size: 2193 × 717. Its exact native generation prompt is retained beside the asset; composition/image-generation history remains in .impeccable. It is conceptual artwork, not a routing result, measured latency, benchmark or provider endorsement. Keep HTML headlines/actions separate. Use empty alt when adjacent text already supplies its meaning.

Public motion follows the request through the optical path: bounded sculpture movement and scroll-linked tracing. Core content stays visible without JavaScript or scroll-animation support. Narrow screens stack the narrative and show the complete path without a sticky scene; reduced motion removes spatial travel and retains state feedback. Docs/console avoid entrance choreography.

Existing routing/empty-state SVGs are semantic geometric diagrams, not replacement raster artwork or exact runtime architecture. No provider logos are included. Historical heimdall-hero-light.png is retained as an unused original asset; it is not the current identity or homepage art.

## Exports and provenance

design/scripts/export-assets.mjs rasterizes SVGs, creates PNG exports/multi-size ICO and mirrors current files into the frontend. design/scripts/record-assets.mjs records SHA-256, source and licenses. Social cards are 1200 × 630 with outlined lettering and the real native sculpture. Inspect via design/preview.html.

Rebuild outline sources with FontTools 4.60.0 and licensed local fonts, then run node design/scripts/export-assets.mjs and node design/scripts/record-assets.mjs. FontTools is build-only, not shipped to the browser. Retain font notices when distributing. Generated/project artwork remains subject to the pending repository distribution license; font licenses do not decide that license or guarantee exclusive rights.

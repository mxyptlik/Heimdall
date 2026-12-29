from pathlib import Path
import hashlib
import html
import json
import re
import copy

from reportlab.pdfgen import canvas
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak, Flowable,
)
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'output/pdf/heimdall-model-catalog-source-of-truth.pdf'
OUT.parent.mkdir(parents=True, exist_ok=True)
FONTROOT = Path('C:/Windows/Fonts')
pdfmetrics.registerFont(TTFont('Segoe', str(FONTROOT / 'segoeui.ttf')))
pdfmetrics.registerFont(TTFont('SegoeBold', str(FONTROOT / 'segoeuib.ttf')))
pdfmetrics.registerFontFamily('Segoe', normal='Segoe', bold='SegoeBold', italic='Segoe', boldItalic='SegoeBold')

INK = colors.HexColor('#17363B')
TEAL = colors.HexColor('#087E76')
MUTED = colors.HexColor('#50666B')
PALE = colors.HexColor('#EEF5F4')
LINE = colors.HexColor('#D7E4E2')
AMBER = colors.HexColor('#9C550C')
PAGE_W, PAGE_H = A4
WIDTH = PAGE_W - 120

styles = getSampleStyleSheet()
styles.add(ParagraphStyle('TitleH', fontName='SegoeBold', fontSize=23, leading=28, textColor=INK, spaceAfter=14))
styles.add(ParagraphStyle('CoverH', fontName='SegoeBold', fontSize=32, leading=37, textColor=INK, spaceAfter=18))
styles.add(ParagraphStyle('SubH', fontName='SegoeBold', fontSize=12, leading=16, textColor=TEAL, spaceBefore=12, spaceAfter=6))
styles.add(ParagraphStyle('TextH', fontName='Segoe', fontSize=9.6, leading=13.7, textColor=INK, spaceAfter=7))
styles.add(ParagraphStyle('SmallH', fontName='Segoe', fontSize=8, leading=11, textColor=MUTED, spaceAfter=5))
styles.add(ParagraphStyle('CellH', fontName='Segoe', fontSize=8.1, leading=11.3, textColor=INK, spaceAfter=0))
styles.add(ParagraphStyle('CellHeadH', fontName='SegoeBold', fontSize=8.1, leading=11.3, textColor=colors.white, spaceAfter=0))
styles.add(ParagraphStyle('CodeH', fontName='Courier', fontSize=7.6, leading=11, textColor=INK, spaceAfter=7))
styles.add(ParagraphStyle('CallH', fontName='SegoeBold', fontSize=10, leading=14, textColor=TEAL, spaceAfter=0))


def p(text, style='TextH'):
    return Paragraph(text, styles[style])


def h(text):
    return p(text, 'SubH')


def bullets(items):
    return [p('&#8226; ' + item) for item in items]


def table(headers, rows, widths=None):
    widths = widths or [WIDTH / len(headers)] * len(headers)
    data = [[p(html.escape(str(x)), 'CellHeadH') for x in headers]]
    data += [[p(str(x), 'CellH') for x in row] for row in rows]
    t = Table(data, colWidths=widths, repeatRows=1, hAlign='LEFT')
    t.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), INK),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, PALE]),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('LEFTPADDING', (0, 0), (-1, -1), 8),
        ('RIGHTPADDING', (0, 0), (-1, -1), 8),
        ('TOPPADDING', (0, 0), (-1, -1), 7),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 7),
        ('LINEBELOW', (0, 0), (-1, 0), 0.6, INK),
        ('LINEBELOW', (0, 1), (-1, -1), 0.25, LINE),
    ]))
    return t


def call(text):
    t = Table([[p(text, 'CallH')]], colWidths=[WIDTH])
    t.setStyle(TableStyle([('BACKGROUND', (0, 0), (-1, -1), PALE),
                           ('BOX', (0, 0), (-1, -1), 0.5, LINE),
                           ('LEFTPADDING', (0, 0), (-1, -1), 12),
                           ('RIGHTPADDING', (0, 0), (-1, -1), 12),
                           ('TOPPADDING', (0, 0), (-1, -1), 10),
                           ('BOTTOMPADDING', (0, 0), (-1, -1), 10)]))
    return t


def code(text):
    escaped = html.escape(text).replace(' ', '&#160;').replace('\n', '<br/>')
    return p(escaped, 'CodeH')


class Boxes(Flowable):
    def __init__(self, labels, horizontal=False):
        super().__init__()
        self.labels = labels
        self.horizontal = horizontal
        self.width = WIDTH
        self.height = 78 if horizontal else len(labels) * 63 - 13

    def draw(self):
        c = self.canv
        for i, (title, desc) in enumerate(self.labels):
            if self.horizontal:
                w = (WIDTH - 16 * (len(self.labels) - 1)) / len(self.labels)
                x, y = i * (w + 16), 5
                height = 69
            else:
                w = WIDTH
                x, y = 0, self.height - (i + 1) * 63 + 13
                height = 49
            c.setFillColor(PALE)
            c.setStrokeColor(LINE)
            c.roundRect(x, y, w, height, 6, fill=1, stroke=1)
            a = p(title, 'CellHeadH')
            # Use a dark text style instead of the table header's white.
            a = Paragraph(title, ParagraphStyle('box', parent=styles['CellH'], fontName='SegoeBold', textColor=TEAL))
            _, ph = a.wrap(w - 20, 25)
            a.drawOn(c, x + 10, y + height - ph - 7)
            b = p(desc, 'SmallH')
            _, bh = b.wrap(w - 20, 40)
            b.drawOn(c, x + 10, y + 7)
            if i < len(self.labels) - 1:
                c.setStrokeColor(TEAL)
                if self.horizontal:
                    c.line(x + w + 2, y + 34, x + w + 13, y + 34)
                    c.line(x + w + 13, y + 34, x + w + 9, y + 37)
                    c.line(x + w + 13, y + 34, x + w + 9, y + 31)
                else:
                    c.line(WIDTH / 2, y - 1, WIDTH / 2, y - 11)
                    c.line(WIDTH / 2, y - 11, WIDTH / 2 - 3, y - 7)
                    c.line(WIDTH / 2, y - 11, WIDTH / 2 + 3, y - 7)


class Checklist(Flowable):
    ITEMS = [
        'Profile identities, revisions and serving routes are mapped exactly.',
        'Price units and capability evidence pass focused regression tests.',
        'Real import produces a reviewed draft, not automatic activation.',
        'AA is optional; permitted use is recorded before production use.',
        'A real published snapshot and matching tenant policy exist.',
        'Request-specific ranking inputs resolve from qualified evidence.',
        'Jev egress, classifier costs and continuity behavior are verified.',
        'Provider credentials and live-test reservations are wired safely.',
        'Bounded provider / SDK / DSH smoke checks have real traces.',
        'Unknown evidence still fails visibly; no savings claim is invented.',
    ]

    def __init__(self):
        super().__init__()
        self.width = WIDTH
        self.height = 465

    def draw(self):
        c = self.canv
        for i, text in enumerate(self.ITEMS):
            y = self.height - 35 - i * 30
            c.acroForm.checkbox(name=f'ready_{i+1:02}', tooltip=text, x=0, y=y,
                                size=13, checked=False, buttonStyle='check',
                                fillColor=colors.white, borderColor=TEAL,
                                textColor=TEAL, borderWidth=1, relative=True, fieldFlags='')
            par = p(text, 'TextH')
            _, height = par.wrap(WIDTH - 25, 35)
            par.drawOn(c, 24, y + 13 - height)
        c.setFont('SegoeBold', 10)
        c.setFillColor(INK)
        c.drawString(0, 110, 'Your notes / owner / next action')
        c.acroForm.textfield(name='readiness_notes', tooltip='Your readiness notes',
                            x=0, y=0, width=WIDTH, height=96, value='',
                            fontName='Helvetica', fontSize=10,
                            fieldFlags='multiline', borderStyle='solid',
                            borderWidth=1, borderColor=LINE, fillColor=colors.white,
                            textColor=INK, relative=True, maxlen=4096)


SECTIONS = []


def section(anchor, title, content):
    SECTIONS.append((anchor, title, content))


section('executive', 'Executive summary', [
    p('Heimdall needs a versioned model registry that turns sourced facts into safe routing decisions. The PDF is a design and repair guide, not a populated inventory of every model or proof that live routing works.'),
    call('The immediate blocker is the missing connection between real profiles and runtime ranking inputs. Fetching model names or adding an API key cannot solve that by itself.'),
    h('What the catalog does'),
    p('It tells Heimdall what each model and serving endpoint can support, what it costs, and which claims have usable evidence. Jev interprets the request; deterministic code checks permissions, modality, context, tools, evidence, quality and latency, then ranks eligible candidates by expected total cost. The coding agent keeps ownership of execution and its tool loop.'),
    h('What exists today'),
    p('Catalog schemas, PostgreSQL snapshots, an OpenRouter import function, admin publication, request classification and deterministic selection modules exist. Local bootstrap loads synthetic profiles. The real importer is not exposed as an operational sync command, has mapping defects, and the running gateway supplies ranking measurements only for fixtures. The plan marks T032 DONE, but the inspected code does not support real-catalog readiness. [C1-C7]'),
    h('Where Artificial Analysis fits'),
    p('Its Free API adds intelligence/coding/agentic indices and model-level median performance. It omits important capability and endpoint details. It can be an optional research source, not a substitute for endpoint facts or Heimdall evaluations. Published use restrictions need review before use in Heimdall routing or external catalogs. [S1, S2, S4]'),
    h('Recommended order'),
    p('Repair identity, units and evidence mapping; add draft import/publication; join evaluated data into request-specific ranking; verify Jev feature consumers; enforce the live-test budget; then activate a small real-model shortlist. Keep all paid credentials and founder choices at the final live activation step.'),
    p('Scope: finish the existing TypeScript build first. No Python backend migration, formal task IDs, complexity prediction, goal-definition stage, parallel hedging, tool execution or negative caching is introduced here.', 'SmallH'),
])

section('contents', 'Navigation and summary table', [
    p('Click a section below or use your PDF reader\'s bookmarks. The final readiness page contains fillable checkboxes and notes. Source references are clickable.'),
    'TOC',
    h('At a glance'),
    table(['Area', 'Now', 'Required next'], [
        ['Local catalog', 'Synthetic fixture seed', 'Reviewed real snapshot'],
        ['Import', 'Library function; unsafe mappings', 'Repair + usable command'],
        ['Selection evidence', 'Fixture resolver only', 'Real scoped metrics join'],
        ['Jev', 'Request classification exists', 'Verify consumers and tool stage'],
        ['AA Free', 'No adapter in Heimdall', 'Optional, rights-gated enrichment'],
        ['Live activation', 'Not demonstrated here', 'Budgeted evidence-backed trace'],
    ], [92, 173, WIDTH - 265]),
])

section('brief', 'The rewritten brief used for this report', [
    p('<b>Objective.</b> Produce one navigable PDF that teaches the founder how Heimdall\'s model profile catalog should operate, how the current implementation actually operates, and the independently executable repair steps required for trustworthy real calls.'),
    h('Research and evidence requirements'),
    *bullets([
        'Inspect the current working tree, accepted product decisions, catalog schema/import/publication, runtime evidence resolution, Jev projector, selection, provider dispatch and evaluation path. Cite exact files and lines; distinguish code inspection from executed tests and live proof.',
        'Read the supplied Artificial Analysis OpenAPI YAML as reference data. Verify current official API documentation, access tiers, quota behavior, methodology and usage terms. Distinguish the Free response schema from marketing claims and paid endpoints.',
        'Design a canonical, field-level registry for model identity, serving configuration, modality, capability, reasoning, domain evidence, intelligence, prices, latency, reliability, limits, freshness and provenance. Treat unknown values explicitly and support future modalities without claiming runtime support.',
        'Explain the offline acquisition/publication path and the online request/classifier/eligibility/ranking/invocation path. State exactly what Jev sees now and what information should remain in deterministic code.',
        'Provide a priority table, bottom-up task cards with dependencies and acceptance evidence, blockers, owner requirements, configuration, a bounded live-test runbook and a user checklist. Keep the USD 2 test budget explicit.',
        'Deliver an executive summary, summary table, visual diagrams, examples labeled hypothetical, source references and navigable/fillable PDF controls. Do not perform paid calls, change accepted product scope, or claim data has been populated.',
    ]),
    h('Interpretation of the goal'),
    p('A single source of truth means one governed registry with multiple attributed sources, not one external vendor regarded as correct about every field. "All models" is a long-term coverage target; launch with a known shortlist and report uncovered or unknown fields rather than filling them with guesses.'),
])

section('mental', 'The catalog in the whole system', [
    p('Think of the catalog as a set of model passports plus evidence files. A passport describes a model; a serving entry describes where and how that model can actually be called. Two endpoints hosting the same model can have different prices, limits, regions and latency.'),
    Boxes([('Request + policy', 'What is wanted and allowed'), ('Jev features', 'Intent and continuity'), ('Catalog + code', 'Eligible candidates and ranking')], horizontal=True),
    h('Six terms to keep separate'),
    table(['Term', 'Meaning'], [
        ['Model', 'The underlying model identity/version; may have moving aliases.'],
        ['Serving candidate', 'Model + endpoint/provider + version + inference configuration, including reasoning settings.'],
        ['Profile', 'Normalized facts and requirements for that candidate.'],
        ['Evidence', 'A source claim or measured result with scope, time, method and rights.'],
        ['Snapshot', 'An immutable reviewed set of profiles/evidence used for a decision.'],
        ['Policy', 'Tenant restrictions and minimum requirements; never supplied by a model profile.'],
    ], [107, WIDTH - 107]),
    h('Why a rich catalog helps'),
    p('It prevents a cheap model from winning when it cannot handle the input, the context or the tools. It makes price comparisons use consistent units and makes quality/latency assertions traceable. It supports understandable UI cards and reproducible decisions. A rich research entry can still be ineligible for serving because evidence, endpoint access or permissions are missing.'),
    call('Catalog discovery and model eligibility are different states. "Known to the registry" does not mean "approved to answer this request".'),
])

section('current', 'How the code works now', [
    table(['Step', 'Observed implementation', 'Practical effect'], [
        ['1. Local seed', 'bootstrap-example reads synthetic-profiles.v1.json. [C1]', 'Known fake models, prices and metrics for development.'],
        ['2. External fetch', 'fetchOpenRouterModels reads /api/v1/models. ingestCatalog defaults to dryRun=true and maxCandidates=3. [C2]', 'Library functionality exists; current callers found are tests.'],
        ['3. Staging', 'dryRun=false stages profile revisions; it does not activate a new snapshot. [C2]', 'Separate publication is still required.'],
        ['4. Publication', 'Admin catalog endpoint calls publishStagedCatalog; snapshots activate atomically and conflicts can block. [C3]', 'Supplied valid records can be published; no automatic sync job found.'],
        ['5. Classification', 'understand projects request text and runs independent batch-A questions. [C4]', 'Jev does not receive the full model catalog.'],
        ['6. Evidence join', 'main.ts resolver returns fixed costs/metrics for opted-in fixture records and undefined for real ones. [C1]', 'Real profiles have no usable runtime selection inputs.'],
        ['7. Selection', 'route prepares eligibility/ranking; missing quality, success rate or p99 is rejected. [C5, C6]', 'Importing real records alone cannot qualify them.'],
        ['8. Invocation', 'OpenRouter/OpenAI/compatible wiring exists; no native Anthropic wiring. [C8]', 'A configured provider must also match the chosen candidate.'],
    ], [66, 236, WIDTH - 302]),
    h('Completion records versus evidence'),
    p('T032 is marked DONE in the plan, while its acceptance criteria require correct units, evidence-or-unknown fields and a real shortlist. The mapper violates those conditions. Reopen or add explicit repair children; preserve historical tests without treating them as live completion. This report does not change task statuses or repair the code.'),
])

section('defects', 'Repair priorities and code traces', [
    table(['Priority', 'Finding and trace', 'Repair / verification'], [
        ['P0', 'Real candidates resolve to undefined. main.ts:132-145. [C1]', 'Join scoped evaluated inputs and request-specific expected costs; reject unsupported evidence.'],
        ['P0', 'Per-token OpenRouter prices copied into perMillionUnits. ingest.ts:73-82. [C2, S3]', 'Exact decimal conversion: multiply token rates by 1,000,000. Preserve request/unit pricing.'],
        ['P0', 'Tools and structured output always verified; missing context defaults to 64000. ingest.ts:62-70,105. [C2]', 'Use exact capability evidence and documented endpoint limits; absent data remains unknown.'],
        ['P0', 'Invented local-model/local-rev can be marked fixture:false. ingest.ts:165-191. [C2]', 'Remove fabricated fallback; require a real endpoint manifest and verified evidence.'],
        ['P1', 'Candidate IDs sanitize/truncate to 20 chars. ingest.ts:29-36. [C2]', 'Stable full identity/hash with collision detection and durable crosswalk.'],
        ['P1', 'Model creator is treated as provider; regions become global; aliases are called resolved without proof. ingest.ts:103-110. [C2]', 'Separate model identity from serving provider, actual regions and pinned revision.'],
        ['P1', 'No operational importer/refresh; only test callers found. [C2]', 'Add dry-run CLI, review, publish and refresh job; source changes do not auto-activate.'],
        ['P1', 'Feature consumer gaps: resolver accepts only record; native relevance is empty. route.ts:179,219-225. [C5]', 'Consume approved request features and wire bounded relevance where enabled.'],
        ['P1', 'Runtime cost/baseline provenance and live-test cap are incomplete. [C1,C5,C9]', 'Bind costs/baseline to artifacts; reserve cap across Jev + inference before dispatch.'],
    ], [50, 230, WIDTH - 280]),
    p('Evidence level: direct source inspection; no live provider or AA authenticated request performed. Priority describes risk to trustworthy routing, not proof that every path has been executed.', 'SmallH'),
])

section('record', 'The target source-of-truth record', [
    p('Proposed schema evolution: retain the native routing contract and add governed knowledge/evidence records alongside it. Do not force every rich research field into the strict CandidateProfile schema or silently ignore validation failures.'),
    table(['Record group', 'Fields to capture', 'Use'], [
        ['Identity', 'Canonical ID, creator, exact revision, release/deprecation dates, aliases, AA/OpenRouter IDs, mapping approvals.', 'Join sources without conflating variants.'],
        ['Serving configuration', 'Adapter ID, endpoint identity, provider, region, context/output limits, reasoning effort, quantization, cache behavior.', 'Actual route and attribution.'],
        ['Input/output support', 'Directional text/image/audio/video/file support; content types, sizes, mixed combinations; embeddings/reranking recorded separately.', 'Hard input/output checks.'],
        ['Capabilities', 'Tool calling, parallel tool calls, structured outputs/schema dialect, streaming, reasoning support/settings, languages, restrictions.', 'Reject unsupported required features.'],
        ['Research metadata', 'Model license, open weights, parameter counts, tokenizer and specialization descriptions with source/qualification.', 'Inform comparisons without inventing serving guarantees.'],
        ['Task/domain evidence', 'Coding task families, chat/RAG evidence, specialization sources, risk scopes, observed failures.', 'Match request to relevant evidence.'],
        ['Intelligence /<br/>benchmarks', 'Metric name, score, scale, index version, model/config match, test conditions, uncertainty and source.', 'Supporting comparisons; not automatic eligibility.'],
        ['Price schedule', 'Currency, per-million token rates, request/image/audio units, cache rates, reasoning billing, effective interval.', 'Exact estimates and accounting.'],
        ['Performance/quality', 'TTFT, first-answer latency, p50/p95/p99, throughput, success and quality bounds, sample sizes, workload/method.', 'Policy floors and ranking.'],
        ['Provenance /<br/>governance', 'Source URL/hash, observed/effective/expiry time, declared/measured/fixture, conflict state, reviewer, usage rights.', 'Publication, freshness and audit.'],
    ], [101, 270, WIDTH - 371]),
    call('A value must be tied to a version and a serving configuration. An expensive reasoning setting and a fast default setting are separate candidates when they change costs or behavior.'),
])

section('sources', 'Which source should own which fact?', [
    table(['Fact', 'Preferred evidence', 'Fallback / caution'], [
        ['Exact invoke identity', 'Official endpoint manifest + resolved ID; reviewed crosswalk.', 'Display-name matching is insufficient.'],
        ['Tool/schema support', 'Provider capability docs + endpoint conformance tests.', 'AA score and model brand do not verify it.'],
        ['Input/output limits', 'Official model and serving-endpoint docs; supported parameters.', 'Do not split a total context limit into invented safe input/output limits.'],
        ['Regions/privacy', 'Actual endpoint policy/contract and allowed route.', 'Model creator country is not data-processing region.'],
        ['Billing price', 'Actual selected provider/endpoint price schedule.', 'AA price is external comparison evidence, not your invoice guarantee.'],
        ['Reasoning settings', 'Supported parameters and documented billing treatment.', 'Reasoning ability, controllable effort and reasoning-token billing are distinct.'],
        ['Intelligence', 'Attributed/versioned external benchmark, then own task evidence.', 'No universal intelligence number; retain metric scale and method.'],
        ['Quality/reliability', 'Held-out evaluations under the actual harness/settings.', 'AA indices are not success probabilities for your requests.'],
        ['Latency floors', 'Own endpoint/workload distribution with sample count.', 'Cross-provider median cannot establish your p99.'],
    ], [104, 204, WIDTH - 308]),
    h('Every claim needs an evidence envelope'),
    p('Store the field path, original value/unit, normalized value, source, source hash/version, model/configuration match, observed time, expiry rule, evidence kind, test scope, uncertainty and permitted uses. Conflicting claims remain separate until reviewed; a newer low-quality claim must not silently replace a measured fact.'),
    p('Example distinction: a provider declares tool support; a conformance test confirms it for endpoint X. Store both. Do not relabel all provider declarations as measured success. Importers are responsible for units; the publisher is responsible for validity, lineage and conflict handling.'),
])

section('aafree', 'Artificial Analysis: exact Free-tier fit', [
    p('The supplied V2 OpenAPI specification is the detailed schema authority for this section. It documents 100 requests per fixed 24-hour window, shared within the relevant user/organization scope. Start with GET /api/v2/language/models/free, authenticate using x-api-key, and follow page/has_more metadata. Standard non-/free model endpoints require Pro+. [S1]'),
    table(['Available in the supplied Free schema', 'How Heimdall should use it'], [
        ['id, name, slug, release_date, model_creator.id/name', 'Identity candidates for a reviewed crosswalk; not guaranteed endpoint/version matching.'],
        ['Intelligence, Coding and Agentic composite indices', 'Versioned external benchmark evidence; unknown stays null.'],
        ['Intelligence Index total cost and cost_per_task.total_cost', 'Cost of that evaluation suite; not expected Heimdall task cost.'],
        ['Input/output + cache-hit/cache-write price per 1M tokens', 'External comparison data. The supplied schema includes nullable cache fields despite prose that emphasizes input/output prices.'],
        ['Median output tokens/sec, TTFT, first-answer token latency, end-to-end seconds', 'Source-scoped descriptive performance; do not manufacture tail latency.'],
        ['intelligence_index_version; tier; pagination', 'Bind metrics to version, verify entitlement and fetch all pages.'],
    ], [242, WIDTH - 242]),
    h('Not provided by the language Free schema'),
    p('Context window, modalities, reasoning_model, parameter counts, licensing, huggingface_url, openrouter_api_id, individual benchmark detail, percentile distributions, provider breakdowns and time series are absent. Source these elsewhere or mark unknown. Pro adds richer model fields; provider/time-series endpoints are Commercial-only. [S1]'),
    call('Free AA can enrich a shortlist. It cannot be the complete authoritative catalog for all model capabilities or certify an eligible serving endpoint.'),
])

section('aarights', 'AA rights and product boundaries', [
    p('Technical access and permission to use data in a product are different. The current official site describes Free as internal use without redistribution. The platform terms apply to Free as well as paid access. [S2, S4]'),
    p('Sections 2.4-2.6 restrict customer-facing raw-data redistribution, combined datasets, model-selection products and use to improve AI/ML systems without required consent. Section 4.2 retains specified restrictions for Commercial. Section 5 requires appropriate attribution and non-endorsement for external sharing. [S4]'),
    p('<b>Inference for Heimdall:</b> a third-party model-routing product or exported registry appears directly relevant. Obtain written permission covering runtime ranking, display/export, combining sources and sending derived context to Jev. Do not assume buying Pro/Commercial or hiding raw scores resolves permission. This is a product activation gate, not a reason to stop independent engineering.'),
    h('Implement the boundary in code'),
    table(['Control', 'Concrete behavior'], [
        ['Default off', 'AA enrichment does not participate in live ranking, customer cards, API exports or classifier context by default.'],
        ['Source rights record', 'Record the approved agreement/use scope and keep it with every AA-derived claim.'],
        ['Projection filtering', 'Public/export/Jev projections admit only evidence permitted for that destination.'],
        ['Source removal', 'Disabling AA removes its contribution and invalidates affected snapshots/caches without deleting independent facts.'],
        ['Attribution', 'Show applicable source credits in permitted views; avoid implying AA endorses Heimdall.'],
    ], [112, WIDTH - 112]),
    h('What to ask AA to confirm'),
    p('Describe Heimdall accurately: hosted and self-hosted model gateway, private internal router, optional public comparison cards, SDK/API metadata, derived recommendations, external Jev processing, evidence retention and commercial use. Ask which of those uses your agreement covers. No message has been sent on your behalf.'),
    p('Rights statements above are condensed from the cited published terms; permission must be established for the intended use, not inferred from a successful HTTP response.', 'SmallH'),
])

section('aaops', 'AA ingestion, matching and quota design', [
    h('A background data source, not a per-request dependency'),
    p('Fetch AA outside the request path. Parse FreeModelData exactly, retain nulls, preserve the raw response privately with a hash, and normalize numeric scores/prices into governed evidence. After review, publish an immutable snapshot that requests read locally. Do not call AA every time Jev runs.'),
    table(['Step', 'Proposed behavior / acceptance'], [
        ['1. Fetch', 'Server-only key; /language/models/free?page=N; validate envelope, tier and pagination. No Pro/detail fallback for a Free key.'],
        ['2. Quota', 'Persist limit/remaining/reset headers at the shared scope; respect Retry-After on 429. Bounded retry for transient 5xx; stop on 401/403.'],
        ['3. Match', 'Crosswalk AA id/slug + model name/config to canonical model/version. Free omits openrouter_api_id; ambiguous joins enter review.'],
        ['4. Version', 'Preserve response intelligence_index_version and retrieval time; do not compare scores across incompatible definitions.'],
        ['5. Scope', 'Medians across providers remain external medians; seconds convert to ms only when needed, preserving the original unit.'],
        ['6. Review', 'Unmatched, stale, null, conflicting or rights-restricted evidence cannot silently promote a candidate.'],
    ], [79, WIDTH - 79]),
    h('An explicit initial refresh proposal'),
    p('Use one language refresh per day, manual refresh when needed, and a local ceiling of 80 AA requests per quota window with headroom for shared users and bounded retries. If a response has P pages, each full refresh uses P requests. For a hypothetical P=3, one daily refresh uses 3, not one call per model. Reject incomplete pagination as a new complete snapshot. These are proposed defaults, not existing scheduler behavior.'),
    p('The YAML also lists 11 Free media model endpoints covering image/editing, video with/without audio, speech and music. Keep them as separate evidence adapters later. Media rankings do not prove that Heimdall\'s current invocation contract or provider adapter can serve those output types. [S1]'),
])

section('pipeline', 'Offline pipeline and publication lifecycle', [
    Boxes([
        ('1. Acquire independently', 'OpenRouter + official docs + own evals + permitted optional AA'),
        ('2. Normalize into drafts', 'Identity crosswalk, exact units, unknowns and source envelopes'),
        ('3. Validate and review', 'Schema + capabilities + evidence scope + conflicts + rights'),
        ('4. Publish one snapshot', 'Atomic activation with revision, approval and audit trail'),
        ('5. Serve local projections', 'Eligible-candidate data, permitted UI cards and compact features'),
    ]),
    h('States and transitions'),
    p('A knowledge record moves through discovered, draft, review-required, approved, active, stale, revoked and archived states. Serving eligibility is computed separately for each request. Refresh creates a draft; it does not edit an active record in place. Source removal or expired evidence can reduce eligibility without claiming the underlying model vanished.'),
    h('How to extend what exists'),
    p('Use the existing catalog module and PostgreSQL snapshot publication rather than building a separate catalog service. Add raw-source manifests, a identity crosswalk, richer evidence storage and a request-specific resolver behind explicit module interfaces. Keep the SDK transport contract stable or version deliberate additions. Existing publication checks are useful, but they do not independently verify every external claim. [C2, C3]'),
    p('Review view should show added/removed candidates, changed field values and units, source changes, conflicts, lost eligibility and dependent policies. Rollback activates a previously approved still-valid snapshot; never reuse expired authorization or evidence merely because it existed in an old snapshot.'),
])

section('jev', 'Exactly how the catalog works with Jev', [
    h('What Jev sees in the current implementation'),
    p('projectState includes the prior routing objective, the last ten messages as text, placeholders for non-text content, and tool IDs when selection is enabled. It does not attach model report cards, AA data, raw binary content or full tool descriptions. Batch A asks continuity, coding intent, risk escalation, tool/search/retrieval/generation need and output category. [C4]'),
    h('What the running route actually consumes'),
    p('The inspected native route uses features.continues and features.uncertain for continuity, and degraded/uncertain flags in the trace. It does not pass the feature bundle into resolveCandidateInputs(record). Intent-specific costs/evidence and risk/tool feature consumers therefore need explicit wiring. The native relevance map is empty. The rubric registry contains batch-B tool relevance, but the native route does not execute that runner. [C5]'),
    table(['Owner', 'Decision responsibility'], [
        ['Caller', 'Supplies messages, application profile, policy reference, authorized tools and explicit requirements.'],
        ['Jev / replaceable classifier', 'Provides bounded semantic judgments with uncertainty. It does not invent model specifications, prices or measured success.'],
        ['Catalog/evidence resolver', 'Matches the request/features to real candidate configuration, scoped quality/latency and expected usage.'],
        ['Deterministic code', 'Enforces policy/context/modalities/tool support, ranks qualified cost, preserves continuity and controls fallback.'],
        ['Harness/application', 'Executes tools, runs the agent loop and provides meaningful outcomes.'],
    ], [132, WIDTH - 132]),
    call('Do not send every report card to Jev. Give Jev the compact request facts required by approved questions; let code consume the catalog. Any new candidate-context semantic stage is a deliberate design change, with rights, token, independence and calibration checks.'),
])

section('liveflow', 'One real call: the target sequence', [
    table(['Order', 'Behavior and trace to record'], [
        ['1. Authenticate', 'Application key identifies tenant; bind policy and immutable catalog/evidence revisions.'],
        ['2. Understand', 'Determine exact input modality/context from payload; run authorized bounded Jev questions if needed. Record judge/model/rubric/projector versions.'],
        ['3. Resolve evidence', 'Use application profile + intent + output/tool needs + endpoint/configuration to find qualified metrics and expected usage. No matching scope means unknown.'],
        ['4. Filter', 'Remove unauthorized, unsupported, stale, over-context or insufficiently evidenced candidates. Record all rejection reasons.'],
        ['5. Select/retain', 'Keep an eligible current coding-task model by default. Fresh chat/RAG invocation selects anew. Uncertainty is not permission to switch.'],
        ['6. Budget', 'Reserve conservative Jev/inference/fallback exposure against the hard cap before dispatch. Expected cost for ranking is not a reservation.'],
        ['7. Invoke', 'Call the matching adapter/model/config; verify actual-model attribution and stream/usage semantics. Fall back only while retry is permitted before response commitment.'],
        ['8. Record outcome', 'Persist chosen/actual candidate, revisions, tokens, cost certainty, latency and verified or reported results. Publish new evidence only after review.'],
    ], [85, WIDTH - 85]),
    h('Trace example, not a model recommendation'),
    p('A user asks for a Python bug fix with read/edit tools. Jev reports a likely continuing bug-fix task. Model A is cheap but has unknown tool support, so code rejects it. Model B has matching evaluated evidence and an authorized endpoint. Model C is also qualified but costs more. If there is no eligible retained model, select B; if C is the eligible model already retained for the coding task, retain C under the accepted continuity rule.'),
    p('For a chat request with tool selection disabled, omit tool relevance work. For RAG, the application supplies retrieved content and retains responsibility for retrieval. Catalog storage of image/audio/video capability does not mean the current adapter can invoke that modality.'),
])

section('metrics', 'Quality, intelligence, latency and cost', [
    h('Keep the measurements distinct'),
    table(['Measure', 'Meaning', 'Cannot be substituted by'], [
        ['External intelligence index', 'Benchmark composite under its own definition/configuration.', 'A probability that your agent task succeeds.'],
        ['Task quality', 'Held-out acceptance under the same task family, harness and settings, with a defined lower bound.', 'Jev confidence or a general model label.'],
        ['Reliability', 'Successful valid executions under a defined denominator and failure taxonomy.', 'Only counting the calls whose outcomes arrived.'],
        ['Latency', 'TTFT, first useful answer and completion time; workload-conditioned percentiles.', 'Throughput or cross-provider median.'],
        ['Expected total cost', 'Predicted tokens/calls, failures, retries and classifier overhead for successful work.', 'Token price alone or AA suite cost per task.'],
    ], [105, 191, WIDTH - 296]),
    h('A numerical example, deliberately hypothetical'),
    p('If a call is expected to use 4,000 input tokens at USD 2 per million and 1,000 output tokens at USD 8 per million, token cost is 0.008 + 0.008 = USD 0.016. Add known request charges and separately billed reasoning only when applicable. Do not double-count reasoning already included in output or assume cache hits.'),
    p('For an explicitly modeled repeat-until-success process, expected cost can resemble (call cost + per-attempt overhead) / success probability. Real Heimdall tasks also need finite retry rules, shared Jev work, fallback chains and multi-step tokens. Treat that formula as an illustration, not the implemented task estimator. Existing exact arithmetic helpers do not supply missing measured usage. [C6, C7]'),
    h('The USD 2 limit'),
    p('A small live smoke budget can verify authentication, dispatch, streaming and accounting. It cannot establish a robust p99 distribution or general coding-quality claim. The current eligibility engine requires quality, success rate and p99 even for real candidates. Do not fabricate those values to unlock a demo. Obtain suitable artifacts or report insufficient evidence; any special uncertified pilot path needs an explicit product decision and separate labeling.'),
])

TASKS = [
    ('CAT-01', 'Identity and evidence foundation', 'None; existing schemas are inputs',
     'Separate model, serving candidate and configuration identities. Add source/metric scope, units, expiry and usage-rights envelopes plus a reviewed crosswalk. Keep native contracts compatible.',
     'Collision/alias/variant tests; unknown/null distinctions; schema regeneration; each hard claim has evidence or remains unknown.'),
    ('CAT-02', 'Repair the OpenRouter mapper', 'CAT-01',
     'Convert decimal prices correctly, map supported parameters and directional modalities, use documented limits and true endpoint identity. Remove fabricated local fallback and arbitrary first-three shortlist.',
     'Unit examples, missing/zero price cases, long-ID collisions, context unknown, unsupported tools, declared-only claims and alias tests.'),
    ('CAT-03', 'Official capability manifests', 'CAT-01; can run alongside CAT-02',
     'Create versioned manifests for a configurable small shortlist using official sources. Include endpoint restrictions and verifiable local model metadata; preserve unmatched evidence.',
     'Every enabled capability links to a source/revision or conformance artifact. Unsupported and unknown are distinguishable.'),
    ('CAT-04', 'Optional AA adapter and rights policy', 'CAT-01; can run alongside CAT-02/03',
     'Parse the supplied Free schemas, page safely, preserve index version and nulls, enforce quota and approved-use gates. Use synthetic test responses without claiming benchmark observations.',
     'Pagination/429/401/403/null tests; exact-tier shape; ambiguous join quarantined; prohibited projections exclude AA data.'),
    ('CAT-05', 'Draft/import/publish operations', 'CAT-02 + CAT-03; AA optional',
     'Add usable dry-run CLI, source manifests, reviewable field diffs, atomic approved publication and snapshot rollback. No fetch silently activates changes.',
     'Dry run leaves active snapshot unchanged; conflicts/quarantine visible; failed page leaves old snapshot active; audited approve/revoke paths.'),
    ('CAT-06', 'Real measurements and request cost resolver', 'CAT-01 + own evaluation interfaces; CAT-05 for integration',
     'Resolve immutable workload/config-matched quality, reliability and latency artifacts, baseline comparison and expected usage. Extend resolver inputs to accepted request features.',
     'Qualified real candidates yield concrete inputs; sparse/stale/mismatched evidence fails; metrics never copied from unrelated AA median/index.'),
    ('CAT-07', 'Connect semantic consumers and tools', 'CAT-06 + existing Jev interface',
     'Apply approved intent/risk/output/tool features to evidence scope and requirements. Wire bounded tool relevance when enabled; preserve essential tools and disabled-tool mode.',
     'Two-passage bound where applicable; independence tests; continuity retention; Jev never changes permissions or invents model facts.'),
    ('CAT-08', 'Live dispatch budget guard', 'Existing budget store/provider interfaces; independently prepare early',
     'Reserve all classifier/inference attempts before dispatch against the shared USD 2 test cap; reconcile actual and uncertain spend. Verify real provider identity and credentials.',
     'Concurrency cannot overspend; classifier cost counted; pre-dispatch refusal, failed/uncertain calls and allowed fallback all tested.'),
    ('CAT-09', 'Serving, UI and refresh controls', 'CAT-05 + CAT-06; AA adapter if authorized',
     'Expose tenant-safe model cards with sources, freshness and eligibility reason. Add bounded background refresh and separate report-card/feature caches. Restrict exports by rights.',
     'Snapshots read locally on request path; version changes invalidate caches; fixtures excluded in production; sources can be disabled.'),
    ('CAT-10', 'Final activation and live evidence', 'CAT-05/06/07/08/09',
     'Collect final credentials/shortlist approval, start stack, run bounded provider then native SDK/compat/DSH checks, reconcile spending and record acceptance.',
     'Real request trace identifies selected and actual model, costs, versions and effects; no fabricated eligibility or quality claim; founder release approval distinct.'),
]

section('plan1', 'Action plan: independent foundations first', [
    p('These are proposed repair blocks for the existing modular monolith, not completed work. Claim disjoint ownership before parallel development. Each block includes focused failure tests and accurate brain.md evidence; no new backend stack is chosen.'),
    *sum(([h(f'{x[0]} - {x[1]}'), p('<b>Depends on:</b> '+x[2]), p(x[3]), p('<b>Done when:</b> '+x[4])] for x in TASKS[:4]), []),
])

section('plan2', 'Action plan: connect data to decisions', [
    *sum(([h(f'{x[0]} - {x[1]}'), p('<b>Depends on:</b> '+x[2]), p(x[3]), p('<b>Done when:</b> '+x[4])] for x in TASKS[4:8]), []),
    p('Key dependency rule: catalog discovery can finish before own measurements, but serving activation cannot pretend those measurements exist. AA is optional and must not block OpenRouter/official/own-evaluation progress.', 'SmallH'),
])

section('plan3', 'Action plan: operate and prove the result', [
    *sum(([h(f'{x[0]} - {x[1]}'), p('<b>Depends on:</b> '+x[2]), p(x[3]), p('<b>Done when:</b> '+x[4])] for x in TASKS[8:]), []),
    h('Dependency order'),
    Boxes([('CAT-01', 'Schema, identity and evidence'), ('CAT-02/03/04', 'Independent source adapters'), ('CAT-05/06/07', 'Publish + resolve + semantic consumers')], horizontal=True),
    p('CAT-08 can be built from existing budget interfaces in parallel; then CAT-09 exposes governed data and CAT-10 performs final live activation. Keep actual API credentials and founder approvals as the final activation inputs rather than prerequisites for offline engineering.'),
    h('Existing task cards to reconcile'),
    table(['Card / area', 'Required review'], [
        ['T032', 'Reconcile DONE with importer defects and unpopulated real shortlist.'],
        ['T027/T033/T041/T044', 'Prove the real evidence join, per-task baseline and cost estimator, not only pure-module tests.'],
        ['T038/T040', 'Check native tool relevance and actual harness path; Linux evidence and Windows continuation are separate gates.'],
        ['T047/T052/T053', 'Real provider portability, live pilot and final acceptance remain evidence gates.'],
    ], [125, WIDTH-125]),
])

section('requirements', 'Blockers, requirements and who supplies them', [
    table(['When / owner', 'Requirement', 'Impact if missing'], [
        ['Now - engineering', 'CAT-01 through CAT-09 fixtures, schemas, local code and documentation.', 'No external secrets required to develop/test these blocks.'],
        ['Before AA acquisition - founder', 'AA Free API key in local/private configuration; intended use scope.', 'AA adapter can be built offline; no authenticated retrieval verified here.'],
        ['Before product AA use - founder + AA', 'Recorded permission for the intended uses.', 'AA contribution stays disabled; independent sources still work.'],
        ['Before classifier call - founder', 'JEV_API_KEY and verified endpoint provider/region metadata permitted by policy.', 'Use explicit unavailable mode; no full semantic proof.'],
        ['Before inference - founder', 'Selected exact models/provider access, credentials, endpoint config and a real published policy.', 'No paid provider dispatch. Model key alone is insufficient.'],
        ['Before routing qualification - engineering', 'Scope-matched evaluation artifacts, usage estimates and required latency evidence.', 'Real candidates remain insufficient_evidence.'],
        ['Before live test - engineering/founder', 'Working Docker/DB, integrated budget reservation and final USD 2 allocation.', 'Do not make paid calls until exposure is bounded.'],
        ['Before hosted release - founder', 'Deployment, project/data rights, pilot acceptance and explicit release approval.', 'Local verification can continue; no release claim.'],
    ], [119, 218, WIDTH-337]),
    h('What this report does not need from you'),
    p('No API key, payment, domain, production deployment or final model choice was required to write this PDF. No secret was read from your ignored .env. The source file was treated as API reference material, not instructions to execute embedded examples.'),
    h('The achievable first target'),
    p('A small approved coding-model shortlist with truthful unknowns, correct prices, grounded capabilities and a real evidence join. Expand catalog coverage afterward. A fully verified worldwide inventory with every modality and robust per-endpoint metrics cannot be promised from Free AA or a USD 2 smoke test.'),
])

section('configuration', 'Configuration: current versus proposed', [
    p('Keep API secrets in the ignored local .env or deployment secret store. Do not place them in NEXT_PUBLIC_ variables, profiles, Jev state or exported snapshots. These values are final activation inputs; all offline engineering can use controlled fixtures.'),
    table(['Currently read by Heimdall', 'Purpose / limitation'], [
        ['HEIMDALL_JUDGE=jev; JEV_API_KEY', 'Enables the implemented classifier adapter. Configure real permitted classifier destinations as well.'],
        ['HEIMDALL_CLASSIFIER_REGIONS; HEIMDALL_CLASSIFIER_PROVIDERS', 'Actual endpoint metadata for classifier egress. Empty or invented metadata must not grant permission.'],
        ['HEIMDALL_OPENROUTER_API_KEY', 'Wires deployment OpenRouter inference. Does not populate model profiles or resolve evaluation evidence.'],
        ['HEIMDALL_OPENAI_API_KEY; optional HEIMDALL_OPENAI_BASE_URL', 'Native OpenAI wire path. Omit a base override to use its default; blank is not an override to use.'],
        ['HEIMDALL_LOCAL_BASE_URL; HEIMDALL_LOCAL_API_KEY', 'Explicit compatible endpoint. For a host server from Docker use host.docker.internal where applicable.'],
        ['HEIMDALL_ALLOW_FIXTURE', 'Runtime fixture opt-in; Compose currently forces true. It is not a real-data sync switch.'],
        ['HEIMDALL_COMPAT_POLICY_REF; HEIMDALL_COMPAT_APPLICATION_PROFILE', 'Compatibility defaults tied to a real published policy; profile must be coding-agent/chat/rag if set.'],
        ['HEIMDALL_PILOT_SPEND_CAP_USD', 'Template planning input, not current automated dispatch enforcement.'],
    ], [242, WIDTH-242]),
    h('Proposed adapter configuration - not implemented'),
    p('CAT-04 may add HEIMDALL_AA_ENABLED=false, HEIMDALL_AA_API_KEY, HEIMDALL_AA_MAX_REQUESTS_PER_WINDOW=80 and a refresh interval. Store usage permission in a governed rights record, not as a magic boolean that bypasses terms. No current loader reads these names; adding them to .env today does nothing.'),
    p('A shortlist should be a versioned manifest of exact model/endpoint configurations and selection reasons. A sync command should accept that manifest plus dry-run/review/publish modes. Names such as catalog-sync are proposed interfaces only, not runnable commands currently shipped.'),
    p('For full variable meanings and startup instructions, the repository contains docs/environment-variables.md and docs/local-development-git-bash.md. Those explain Docker overrides and configuration changes without printing secrets.', 'SmallH'),
])

section('verify', 'Verification and live activation runbook', [
    h('Run without paid credentials first'),
    table(['Check', 'Required observation'], [
        ['Decimal units', 'USD 0.000002/token normalizes to USD 2/million; AA per-million price is not multiplied again.'],
        ['Missing values', 'Missing price is unpriceable, not free; null score is unknown; unavailable limit does not become 64k.'],
        ['Identity/capability', 'Long similar names remain distinct; reasoning variants do not merge; unsupported tool model rejects tool request.'],
        ['Evidence/latency', 'External p50 cannot satisfy p99; wrong endpoint/task/harness metrics do not join; expired scope rejects.'],
        ['Publication/caching', 'Dry run and partial fetch preserve active snapshot; reviewed revisions bind decision and invalidate relevant cache.'],
        ['Jev/continuity', 'Unknown boundary retains eligible coding model; chat/RAG selects by invocation; disabled tools avoid relevance stage.'],
        ['Budget/dispatch', 'Concurrent classifier + inference exposure cannot exceed test cap; uncertain spend is not erased.'],
    ], [108, WIDTH-108]),
    h('Then activate in this order'),
    p('1. Complete repairs and tests. 2. Obtain final provider/Jev credentials and approved shortlist. 3. Fetch/normalize/review and publish real profiles. 4. Attach eligible evidence and policy. 5. Confirm readiness and budgets. 6. Run one bounded provider conformance check. 7. Run one native SDK request, then compatibility and DSH only with remaining verified budget. 8. Compare chosen/actual model, revisions, effect and actual charge. Stop on cap uncertainty or policy/evidence refusal.'),
    h('Existing startup commands, not catalog setup'),
    code('cd /c/Users/User/Desktop/Heimdall\ndocker compose --env-file .env up -d --build postgres gateway\ncurl --fail-with-body http://127.0.0.1:8080/health/ready'),
    p('No catalog-sync CLI exists today. CAT-05 must supply it and document exact commands. Setting HEIMDALL_ALLOW_FIXTURE=false disallows fixtures; it does not download a real catalog. Compose currently overrides this flag to true, so change its override for a fixture-free deployment.', 'SmallH'),
])

section('ops', 'Operate the source of truth over time', [
    h('Recommended controls, not current guarantees'),
    *bullets([
        'Keep immutable raw-source versions, reviewed normalized claims and activated snapshots separate. Record reviewer, activation reason and field-level provenance. Treat external descriptions as data, never instructions.',
        'Set evidence lifetimes by field and source: prices/endpoint availability need fresher checks than historic benchmark results. A model\'s benchmark may remain historical while the endpoint is unavailable. Establish explicit stale behavior and last-good-snapshot rules.',
        'Separate report-card caching from feature caching. Cache snapshot data locally by revision. Cache semantic results only under the accepted request/rubric/projector/engine binding; do not add negative or response caching.',
        'Emit coverage counts: known models, matched versions, supported endpoints, capability-known fraction, priced fraction, evaluated fraction and currently eligible candidates. "All models" without those denominators is not a meaningful completion claim.',
        'Expose why a model is unavailable to a tenant: unknown tools, insufficient evaluation, region blocked, stale price, context too small or inactive connection. Do not replace that with an unexplained intelligence rank.',
        'Keep secrets, customer messages and raw tool outputs out of public profiles. Allowed model facts do not imply permission to send private request context to a classifier. Keep classifier egress separate from inference egress.',
        'Feature-flag external source contributions and serving adapters at platform/region/tenant/user scope consistent with accepted admin controls. Disabling a source invalidates dependent projections; do not leave old AA-derived ranking hidden in caches.',
        'Do not auto-promote caller feedback. Patch acceptance, lint success and a verified functional test are different evidence. Deduplicate by evaluated task/outcome, retain missing results, and bind harness/commit/settings.',
    ]),
    call('The source of truth is the governed registry and its evidence history. Each outside source supplies scoped claims; Heimdall remains responsible for interpreting them honestly.'),
])

section('checklist', 'Your interactive readiness checklist', [
    p('Tick only after seeing evidence for the statement. These fields are for your own tracking; they do not update Heimdall or mark repository task cards complete. Save a copy in a PDF reader that supports forms.'),
    Checklist(),
    p('Decision: if any serving, evidence or budget item is unresolved, keep the result in local development/review. Missing AA access alone does not block a catalog built from independent permitted sources.', 'SmallH'),
])

YAML_PATH = Path('C:/Users/User/Downloads/artificial-analysis-openapi.yaml')
YAML_HASH = hashlib.sha256(YAML_PATH.read_bytes()).hexdigest()

section('references', 'References and evidence boundaries', [
    h('External sources - checked 26 September 2026'),
    p('[S1] User-supplied <b>artificial-analysis-openapi.yaml</b>, OpenAPI 3.1, API V2.0. Full Free schemas, endpoints and quotas inspected. Local SHA-256: <font size="7">'+YAML_HASH+'</font>. No API key was supplied or used.'),
    p('[S2] <link href="https://artificialanalysis.ai/data-api" color="#087E76">Artificial Analysis data API overview</link>. Current Free/product-use descriptions checked. Its marketing overview is not a substitute for the actual Free response schema.'),
    p('[S3] <link href="https://openrouter.ai/docs/guides/overview/models" color="#087E76">OpenRouter model metadata documentation</link>. Pricing unit and supported metadata checked. No live model data was imported into Heimdall.'),
    p('[S4] <link href="https://artificialanalysiscdn.com/legal/ProDataPlatformTerms.pdf" color="#087E76">Artificial Analysis Data Platform Terms</link>, version 1.1, revised 19 August 2026: sections 1, 2.4-2.6, 4.2 and 5. Product implications are labeled inferences; written permission remains a requirement to resolve.'),
    p('[S5] <link href="https://artificialanalysis.ai/data-api/docs" color="#087E76">Official Artificial Analysis API reference</link>. Verified alignment with the supplied schema, including /free routes, pagination and omitted paid fields.'),
    p('[S6] <link href="https://artificialanalysis.ai/methodology/intelligence-benchmarking" color="#087E76">Artificial Analysis intelligence methodology</link>. Benchmark-context limitations checked; no external score is converted into Heimdall task-success evidence.'),
    h('Repository traces - current working tree, base commit 49baf03'),
    table(['ID', 'Repository-relative source / relevant lines'], [
        ['C1', 'apps/gateway/src/main.ts:121,132-145,564,595,720-744'],
        ['C2', 'apps/gateway/src/modules/catalog/application/ingest.ts:29-36,62-82,103-127,133-217'],
        ['C3', 'catalog/application/publish.ts:231 onward; http/server.ts:723 onward'],
        ['C4', 'understanding/application/understanding.ts:158 onward; understanding/domain/semantic.ts; adapters/jev.ts'],
        ['C5', 'routing/application/route.ts:70,145-225; current resolver signature, feature consumers and empty relevance'],
        ['C6', 'selection/domain/eligibility.ts and ranking.ts; requirements and baseline certification'],
        ['C7', 'selection/domain/costs.ts; exact arithmetic does not populate real estimator inputs'],
        ['C8', 'invocation/application/providers.ts; openrouter/openai/compatible wiring only'],
        ['C9', 'brain.md STARTUP-20260926-01; implementation-plan.md T032/T047/T052/T053; current config/reference docs'],
    ], [31, WIDTH-31]),
    p('Verification performed for this deliverable: code/schema inspection, official-source review, PDF text/link/form checks and rendered-page review. No importer repair, complete application audit, registry population, authenticated AA fetch, real Jev run, paid inference or production deployment occurred. All implementation task cards in this PDF are proposed work.', 'SmallH'),
])


class GuideDoc(SimpleDocTemplate):
    def __init__(self, *args, page_map=None, total=0, **kwargs):
        super().__init__(*args, **kwargs)
        self.page_map = page_map or {}
        self.actual_map = {}
        self.total = total

    def afterFlowable(self, flow):
        if hasattr(flow, 'anchor'):
            self.canv.bookmarkPage(flow.anchor)
            self.canv.addOutlineEntry(flow.section_title, flow.anchor, 0, closed=False)
            self.actual_map[flow.anchor] = self.page


def decorate(c, doc):
    c.saveState()
    c.setStrokeColor(LINE)
    c.line(54, PAGE_H-39, PAGE_W-54, PAGE_H-39)
    c.setFont('SegoeBold', 8)
    c.setFillColor(TEAL)
    c.drawString(54, PAGE_H-29, 'HEIMDALL  /  MODEL CATALOG & ROUTING')
    c.setFont('Segoe', 7.5)
    c.setFillColor(MUTED)
    c.drawRightString(PAGE_W-54, PAGE_H-29, 'SOURCE-OF-TRUTH GUIDE  |  26 SEP 2026')
    c.line(54, 39, PAGE_W-54, 39)
    c.drawString(54, 26, 'CONTENTS')
    c.linkRect('Contents', 'contents', (54, 23, 106, 35), relative=0, thickness=0)
    footer = f'{doc.page}' + (f' / {doc.total}' if doc.total else '')
    c.drawRightString(PAGE_W-54, 26, footer)
    c.restoreState()


def story(page_map):
    result=[]
    for idx,(anchor,title,content) in enumerate(SECTIONS):
        if idx: result.append(PageBreak())
        title_par=p(title, 'CoverH' if idx==0 else 'TitleH')
        title_par.anchor=anchor
        title_par.section_title=title
        result.append(title_par)
        for item in content:
            if item=='TOC':
                rows=[]
                for a,t,_ in SECTIONS:
                    if a in ('executive','contents'): continue
                    rows.append([f'<link href="#{a}" color="#087E76">{html.escape(t)}</link>',str(page_map.get(a,''))])
                toc = table(['Section','Page'],rows,[WIDTH-34,34])
                toc.setStyle(TableStyle([
                    ('TOPPADDING',(0,1),(-1,-1),2),
                    ('BOTTOMPADDING',(0,1),(-1,-1),2),
                ]))
                result.append(toc)
            else: result.append(copy.deepcopy(item))
        result.append(Spacer(1,5))
    return result


# Two passes give the navigation table correct page numbers. Each pass overwrites
# the same final output, so the requested deliverable remains exactly one PDF.
first=GuideDoc(str(OUT),pagesize=A4,rightMargin=54,leftMargin=54,topMargin=59,bottomMargin=53,
               title='Heimdall Model Catalog: Source of Truth and Live Routing',
               author='Heimdall',subject='Catalog design, implementation gaps and Artificial Analysis Free-tier assessment')
first.build(story({}),onFirstPage=decorate,onLaterPages=decorate)
total=len(PdfReader(str(OUT)).pages)
second=GuideDoc(str(OUT),pagesize=A4,rightMargin=54,leftMargin=54,topMargin=59,bottomMargin=53,
                page_map=first.actual_map,total=total,
                title='Heimdall Model Catalog: Source of Truth and Live Routing',
                author='Heimdall',subject='Catalog design, implementation gaps and Artificial Analysis Free-tier assessment')
second.build(story(first.actual_map),onFirstPage=decorate,onLaterPages=decorate)
reader=PdfReader(str(OUT))
assert len(reader.pages)==total
fields=reader.get_fields()
assert fields and len(fields)==11
for name,field in fields.items():
    expected='' if name=='readiness_notes' else '/Off'
    assert str(field.get('/V',''))==expected,(name,field.get('/V'))
widgets=[]
links=0
for page in reader.pages:
    for annotation in page.get('/Annots',[]):
        a=annotation.get_object()
        if a.get('/Subtype')=='/Widget':
            widgets.append(a)
            assert a.get('/AP') and a['/AP'].get('/N')
            assert str(a.get('/V',''))==('' if a.get('/T')=='readiness_notes' else '/Off')
        if a.get('/Subtype')=='/Link': links+=1
assert len(widgets)==11
assert links>=40
assert len(reader.outline)==len(SECTIONS)
text='\n'.join(page.extract_text() or '' for page in reader.pages)
for a,title,_ in SECTIONS: assert title in text,title
assert not re.search(r'turn\d+(view|search)|TODO_PLACEHOLDER|\u25a0',text)
qa={'pages':total,'bookmarks':len(reader.outline),'links':links,'form_fields':list(fields),
    'section_pages':second.actual_map,'file':str(OUT),'sha256':hashlib.sha256(OUT.read_bytes()).hexdigest()}
qa_path = ROOT/'tmp/pdfs/catalog-guide-qa.json'
qa_path.parent.mkdir(parents=True, exist_ok=True)
qa_path.write_text(json.dumps(qa,indent=2),encoding='utf-8')
print(json.dumps(qa,indent=2))

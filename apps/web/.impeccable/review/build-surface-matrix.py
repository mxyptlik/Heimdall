"""Generate a source/evidence register; absence stays unverified, never inferred."""
from pathlib import Path
import json
import re

repo = Path(__file__).resolve().parents[4]
review = Path(__file__).parent
app = repo / 'apps/web/src/app'
def records(name):
    return json.loads((review / name).read_text(encoding='utf-8-sig'))

desktop = records('routes-desktop.json') + records('fix-round-1-desktop.json')
mobile = records('fix-round-1-mobile.json')
extra = records('responsive-extra.json')
dark = records('theme-persistence.json')
states = records('states.json')
rows = []
for source in sorted(app.rglob('page.tsx')):
    relative = source.relative_to(app).as_posix()
    route = '/' + relative.removesuffix('/page.tsx') if relative != 'page.tsx' else '/'
    pattern = re.escape(route)
    pattern = pattern.replace(r'\[\.\.\.slug\]', '.+').replace(r'\[doc\]', '[^/]+')
    for key in ['ticketId', 'requestId']:
        pattern = pattern.replace(re.escape('[' + key + ']'), '[^/]+')
    def matches(url):
        url = url.split('?')[0]
        if route == '/docs/[...slug]' and url == '/docs/reference':
            return False
        return bool(re.fullmatch(pattern, url))
    d = sorted({r['url'].split('?')[0] for r in desktop if matches(r['url'])})
    m = sorted({r['url'].split('?')[0] for r in mobile if matches(r['url'])})
    widths = sorted({r['requestedWidth'] for r in extra if matches(r['route'])})
    dark_match = any(matches(r['route']) for r in dark)
    state_modes = sorted({r['mode'] for r in states if matches(r.get('path', r.get('requested', '')))})
    if route.startswith('/admin'):
        mode, scope, checks = 'Operate', 'RD022', 'Operator contract/unit tests; real operations unverified'
    elif route.startswith('/console'):
        mode, scope, checks = 'Operate', 'RD017–RD021', 'Shared/navigation/exports/stream and gateway contract tests; real mutations unverified'
    elif route.startswith('/docs'):
        mode, scope, checks = 'Read', 'RD004/RD009/RD014/RD015', 'Parser/search/composed anchors/public examples; private-content check'
    elif route in ['/signin', '/signup']:
        mode, scope, checks = 'Operate', 'RD016', 'Auth phase/return URL/form contracts; real credentials/callback unverified'
    elif route in ['/', '/product', '/models', '/setup', '/self-host']:
        mode, scope, checks = 'Persuade', 'RD011/RD012', 'Public example/schema/brand/shared-control tests'
    else:
        mode, scope, checks = 'Read', 'RD013', 'Shared/source-backed content; live status/email/legal approval unverified'
    desktop_label = f'{len(d)} path(s), DOM' if d else 'No recorded DOM sweep'
    mobile_label = '390px DOM' if m else 'Shared responsive source; no final-route DOM capture'
    if widths:
        mobile_label += '; ' + '/'.join(map(str, widths)) + 'px DOM'
    theme_label = 'Light; native dark capture' if dark_match else 'Light; dark source/tokens only'
    state_label = ', '.join(state_modes) if state_modes else 'Shared/source/test coverage; no explicit route-state capture'
    rows.append(f'| `{route}` / `{relative}` | {mode}; {scope} | {desktop_label} | {mobile_label} | {theme_label} | {state_label} | {checks} |')

header = '''# Heimdall redesign source and verification matrix

Generated from the actual 38 `page.tsx` sources and retained browser JSON on 2026-09-27. This is a coverage register, not a claim that every state was visually captured or every live flow ran. Copy/layout task ownership corresponds to the completed RD ledger and initial full source audit. Shared styles/components apply to all routes; sampled screenshots and independent review do not certify unsampled variants.

Evidence lives in `apps/web/.impeccable/review`: original 48-route desktop sweep, first-fix 16 desktop/17 mobile observations, supplemental 15 narrow/tablet/desktop observations, theme persistence and empty/viewer/error/denied state records. Primary native captures, disclosure-open capture and exact title-anchor navigation proof are listed in the review/fix packets. Protected records use a nonpersistent loopback fixture; writes fail 501. DOM sweeps are not pixel screenshots or live provider/auth proof.

| Route / page source (under apps/web/src/app) | Mode / copy-layout scope | Desktop evidence | Mobile/reflow evidence | Theme evidence | Explicit fixture states | Functional evidence and limits |
| --- | --- | --- | --- | --- | --- | --- |
'''
footer = '''
## Cross-surface checks and remaining limits

- Loading, validation, empty, error, refusal, permission and recovery variants are implemented through shared components/route branches and covered where applicable by deterministic tests. A test or inspected source is distinguished from an explicitly captured route state above. An empty dataset is not evidence of a successful live mutation.
- Configured Google/password form presentation, unavailable-discovery state, verification/recovery phases and safe return URLs have source/test evidence; real signup/OTP/database sessions/Google callback remain activation work.
- Keyboard skip link was visibly focused with a solid ring; Enter reached #main and the next Tab entered main documentation navigation. Shared tabs/dialog focus behavior has component regression tests. No claim is made that every route was traversed with a screen reader.
- Reduced-motion/unsupported-timeline still fallbacks and system-theme detection are source-backed. Actual preference emulation, 200% zoom, screen-reader output and physical touch remain human/device pilot checks. The IAB's native zoom attempt did not change viewport/devicePixelRatio.
- Dark mode was observed persisting across the three captured route families and restored to light; other dark routes have source/token coverage only. No dark/zoom extension of the independent five-fix verdict is claimed.
- Docs generation checks 13 content records (12 public articles and one internal/private record). Public hub/reference/navigation exclude private content. Dynamic article rows cover multiple actual slugs, not one invented standalone page.
- Existing backend/provider/catalog/classifier/budget/license/legal/CI/release gates are listed in the handoff. This matrix closes none of them and does not claim an application free of all bugs.
'''
output = repo / 'docs/frontend/redesign-surface-matrix-2026-09-27.md'
output.write_text(header + '\n'.join(rows) + '\n' + footer, encoding='utf-8')
print(f'Registered {len(rows)} actual page sources; absence of route evidence preserved.')

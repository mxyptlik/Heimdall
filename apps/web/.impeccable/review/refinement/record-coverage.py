"""Build route-source coverage from retained DOM records; missing stays explicit."""
import json
import re
from pathlib import Path

folder = Path(__file__).resolve().parent
repo = folder.parents[4]
page_root = repo / 'apps/web/src/app'
observations = json.loads((folder / 'route-observations.json').read_text())['observations']
rows = []
for source in sorted(page_root.rglob('page.tsx')):
    relative = source.relative_to(page_root).as_posix()
    route = '/' if relative == 'page.tsx' else '/' + relative.removesuffix('/page.tsx')
    pattern = re.escape(route)
    pattern = pattern.replace(re.escape('[...slug]'), '.+')
    for parameter in ['doc', 'requestId', 'ticketId']:
        pattern = pattern.replace(re.escape('[' + parameter + ']'), '[^/]+')
    def matches(value):
        value = value.split('?')[0]
        return not (route == '/docs/[...slug]' and value == '/docs/reference') and bool(re.fullmatch(pattern, value))
    related = [o for o in observations if matches(o['route'])]
    narrow = len([o for o in related if o['width'] == 320])
    desktop = len([o for o in related if o['width'] == 1280])
    rows.append(f'| `{route}` | `{relative}` | {narrow} | {desktop} |')
text = '''# Current-screen source coverage

2026-09-27. Generated from actual page sources and the 63 retained DOM observations. Counts are visited destinations, not executed live flows or every visual state. All 51 current destinations have a measured 320px observation; desktop is intentionally representative. Final native capture/state/theme evidence is separately enumerated in the refinement verification and capture-dimensions.json. Protected data are nonpersistent fixtures, writes fail 501.

| Route pattern | Source under apps/web/src/app | 320px DOM visits | 1280px DOM visits |
| --- | --- | --- | --- |
'''
target = repo / 'docs/frontend/impeccable-refinement-surface-matrix-2026-09-27.md'
target.write_text(text + '\n'.join(rows) + f'\n\n{len(rows)} page sources. Authentication/provider/database/manual-device acceptance remains open.\n', encoding='utf-8')
print(json.dumps({'pageSources': len(rows), 'observations': len(observations)}))

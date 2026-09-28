"""Outline licensed local lettering and export the approved optical identity.

Run from the repository root with fonttools 4.60.0 available. Raster export is
the separate export-assets.mjs step. No installed OS font is needed.
"""
from pathlib import Path
from base64 import b64encode
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen

ROOT = Path(__file__).resolve().parents[2]
font = instantiateVariableFont(TTFont(ROOT / 'apps/web/src/fonts/PlayfairDisplay.ttf'), {'wght': 500})
body_font = TTFont(ROOT / 'apps/web/src/fonts/Biryani-Regular.ttf')


def lettering(text, size, x, y, color, face=font):
    glyphs = face.getGlyphSet()
    cmap = face.getBestCmap()
    scale = size / face['head'].unitsPerEm
    paths = []
    for char in text:
        name = cmap.get(ord(char), '.notdef')
        pen = SVGPathPen(glyphs)
        glyphs[name].draw(TransformPen(pen, (scale, 0, 0, -scale, x, y)))
        if pen.getCommands():
            paths.append(f'<path d="{pen.getCommands()}"/>')
        x += face['hmtx'][name][0] * scale
    return f'<g fill="{color}">{"".join(paths)}</g>'


def mark(color, x=0, y=0, scale=1):
    return f'<g transform="translate({x} {y}) scale({scale})" fill="none" stroke="{color}" stroke-width="2.5"><path d="M5 5v22M27 5v22M5 16h22"/><circle cx="16" cy="16" r="5"/></g>'


def svg(width, height, content):
    return f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-label="Heimdall">{content}</svg>\n'


def save(path, text):
    (ROOT / path).write_text(text, encoding='utf-8')


variants = {'light': '#ad3d18', 'dark': '#ffa879', 'mono': '#292724', 'white': '#ffffff'}
for name, color in variants.items():
    save(f'design/brand/exports/mark-{name}.svg', svg(96, 96, mark(color, scale=3)))
    save(f'design/brand/exports/wordmark-{name}.svg', svg(350, 96, mark(color, 0, 12, 2.25) + lettering('Heimdall', 52, 96, 64, color)))
save('design/brand/source/heimdall-mark.svg', (ROOT / 'design/brand/exports/mark-light.svg').read_text(encoding='utf-8'))
save('design/brand/source/heimdall-wordmark.svg', (ROOT / 'design/brand/exports/wordmark-light.svg').read_text(encoding='utf-8'))
save('design/brand/exports/favicon.svg', svg(32, 32, '<rect width="32" height="32" rx="6" fill="#f6f4f0"/>' + mark('#ad3d18')))
save('design/brand/exports/app-icon.svg', svg(512, 512, '<rect width="512" height="512" rx="96" fill="#ad3d18"/>' + mark('#fffdfa', 64, 64, 12)))

plate = b64encode((ROOT / 'apps/web/public/illustrations/redesign/routing-plate.png').read_bytes()).decode('ascii')
for name, canvas, ink, accent, lines in [
    ('site', '#f6f4f0', '#292724', '#ad3d18', ['The right model', 'for the work.']),
    ('docs', '#1c1917', '#f5efe7', '#ffa879', ['Build your first', 'Heimdall integration.']),
]:
    content = f'<rect width="1200" height="630" fill="{canvas}"/>' + mark(accent, 68, 48, 1.3)
    content += lettering('Heimdall', 32, 128, 80, ink)
    content += lettering(lines[0], 66, 72, 205, ink) + lettering(lines[1], 66, 72, 287, ink)
    content += f'<image href="data:image/png;base64,{plate}" x="214" y="351" width="850" height="278"/>'
    content += lettering('Model routing. Your policy. Your control.', 18, 72, 330, accent, body_font)
    save(f'design/social/{name}-og.svg', svg(1200, 630, content))

# Existing geometric diagrams keep their meaning while adopting the new tokens.
replacements = {'#165B44': '#ad3d18', '#526158': '#66615b', '#18231D': '#292724', '#FAFAF7': '#f6f4f0', '#DCE3DC': '#d6cfc5'}
for path in (ROOT / 'design/illustrations').glob('*.svg'):
    text = path.read_text(encoding='utf-8')
    for old, new in replacements.items():
        text = text.replace(old, new)
    path.write_text(text, encoding='utf-8')
print('Built original optical mark and licensed outlined wordmark/social sources.')

"""QA only: reconstruct measured native scroll frames, with provenance disclosed.

This does not produce untouched full-page screenshots. Sticky scroll states remain
in the atlas; the original frames and JSON positions are the review authority.
"""
from pathlib import Path
from PIL import Image, ImageDraw
import json
import math

root = Path(__file__).parent
for prefix, target_width in [('desktop', 1440), ('mobile', 390)]:
    frames = json.loads((root / f'{prefix}-scroll.json').read_text(encoding='utf-8'))
    first = Image.open(root / frames[0]['file']).convert('RGB')
    scale = first.height / frames[0]['height']
    atlas = Image.new('RGB', (first.width, math.ceil(frames[-1]['body'] * scale)), '#faf6f1')
    for i, frame in enumerate(frames):
        image = Image.open(root / frame['file']).convert('RGB')
        top = round(frame['y'] * scale)
        end = round(frames[i + 1]['y'] * scale) if i + 1 < len(frames) else atlas.height
        part = image.crop((0, 0, image.width, min(image.height, end - top)))
        if part.width != atlas.width:
            part = part.resize((atlas.width, part.height))
        atlas.paste(part, (0, top))
    atlas = atlas.resize((target_width, round(atlas.height * target_width / atlas.width)))
    atlas.save(root / f'{prefix}.png')

files = sorted(
    [p for p in root.glob('*-desktop.png') if p.name != 'console-desktop.png']
    + list(root.glob('*-mobile.png'))
    + [root / 'desktop-viewport.png', root / 'user-1024.png']
)
for start in range(0, len(files), 6):
    sheet = Image.new('RGB', (1500, 1100), '#ddd8d0')
    draw = ImageDraw.Draw(sheet)
    for i, path in enumerate(files[start:start + 6]):
        image = Image.open(path).convert('RGB')
        image.thumbnail((490, 510))
        x, y = (i % 3) * 500, (i // 3) * 550
        draw.text((x + 8, y + 6), path.name, fill='#171412')
        sheet.paste(image, (x + (500 - image.width) // 2, y + 30))
    sheet.save(root / f'inspection-sheet-{start // 6}.png')
print(f'Built disclosed scroll atlases and opened {len(files)} screenshot files for contact sheets.')

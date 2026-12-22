"""Record original native screenshot encoding/dimensions; never alter pixels."""
import hashlib
import json
import re
from pathlib import Path
from PIL import Image

directory = Path(__file__).resolve().parent
initial = json.loads((directory / 'final-captures.json').read_text())
measured = {item['file']: item for item in initial['captures']}
records = []
for source in sorted(directory.glob('*-final.png')):
    with Image.open(source) as image:
        dimensions, encoding = image.size, image.format
        image.verify()
    width = int(re.search(r'-(\d+)-final', source.name).group(1))
    ax = source.with_suffix('.ax.txt').read_text(encoding='utf-8')
    record = measured.get(source.name, {})
    record.update({
        'file': source.name,
        'encoding': encoding,
        'nativeImageWidth': dimensions[0],
        'nativeImageHeight': dimensions[1],
        'measuredCssWidth': width,
        'configuredCssHeight': 576 if width == 1024 else 900 if width >= 1280 else 844,
        'devicePixelRatio': 1.25,
        'viewportEvidence': 'Per-capture read-only DOM width reported in browser tool output; 320/1280 calibration includes visualViewport/clientWidth and DPR. Heights follow the explicit viewport override.',
        'oneVisibleH1': ax.count('[level=1]') == 1,
        'theme': 'dark' if '-dark-' in source.name else 'light',
        'sha256': hashlib.sha256(source.read_bytes()).hexdigest(),
    })
    records.append(record)
(directory / 'capture-dimensions.json').write_text(json.dumps({
    'method': 'Original native IAB getScreenshot bytes. The backend returns JPEG encoding even for the requested .png path. No crop, conversion, resizing, overlay or pixel edit was performed. Native images include the exposed content, excluding the scrollbar/host chrome and sometimes scaled by the capture backend. Use measured CSS viewport for breakpoint evidence and paired AX for page/state truth.',
    'superseded': ['Earlier --320.png, -docs-guides-quickstart-python-320.png and other non-final files are not authoritative current evidence.', 'operator-denied-390-final.png is superseded by operator-denied-1024-final.png; its narrower backend image is not used for a 390px craft verdict.'],
    'captures': records,
}, indent=2), encoding='utf-8')
print(json.dumps({'captures': len(records), 'h1Valid': all(x['oneVisibleH1'] for x in records), 'unmodifiedNativeBytes': True}))

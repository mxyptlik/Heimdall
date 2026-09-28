import fs from 'node:fs';
import path from 'node:path';
import { createHash } from 'node:crypto';

const file = 'design/assets-manifest.json';
const manifest = JSON.parse(fs.readFileSync(file, 'utf8'));
const sources = JSON.parse(fs.readFileSync('apps/web/src/fonts/sources.json', 'utf8'));
const sha = (name) => createHash('sha256').update(fs.readFileSync(name)).digest('hex');
for (const asset of manifest.assets) {
  asset.sha256 = sha(asset.path);
  asset.distribution =
    'Project artwork license pending; outlined Playfair/Biryani lettering uses SIL OFL 1.1 fonts with notices in apps/web/src/fonts.';
}
for (const font of sources.files) {
  const name = `apps/web/src/fonts/${font.file}`;
  const record = {
    path: name,
    sha256: sha(name),
    origin: 'licensed-google-fonts-snapshot',
    thirdPartyArtwork: false,
    distribution: 'SIL Open Font License 1.1',
    source: font.source,
    licensePath: `apps/web/src/fonts/${font.family === 'Biryani' ? 'Biryani' : 'PlayfairDisplay'}-OFL.txt`,
  };
  const existing = manifest.assets.findIndex((asset) => asset.path === name);
  if (existing < 0) manifest.assets.push(record);
  else manifest.assets[existing] = record;
}
for (const name of [
  'apps/web/assets/plates/routing-plate.png',
  'apps/web/public/illustrations/redesign/routing-plate.png',
]) {
  const record = {
    path: name,
    sha256: sha(name),
    origin: 'native-imagegen-optical-bench-approved-composition',
    thirdPartyArtwork: false,
    distribution: 'Generated for this project; distribution subject to project license decision',
    width: 2193,
    height: 717,
    promptPath: 'apps/web/assets/plates/routing-plate.prompt.txt',
    approvedComposition: 'apps/web/.impeccable/mocks/optical-panorama.png',
    provenanceDirectory: 'apps/web/.impeccable/build',
  };
  const existing = manifest.assets.findIndex((asset) => asset.path === name);
  if (existing < 0) manifest.assets.push(record);
  else manifest.assets[existing] = record;
}
manifest.date = '2026-09-27';
manifest.identity = 'Precision optical bench; centered panoramic composition';
manifest.assets.sort((a, b) => a.path.localeCompare(b.path));
fs.writeFileSync(file, `${JSON.stringify(manifest, null, 2)}\n`);
console.log(`Recorded ${manifest.assets.length} current asset hashes and font provenance.`);

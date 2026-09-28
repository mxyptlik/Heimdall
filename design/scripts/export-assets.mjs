import fs from 'node:fs';
import path from 'node:path';
let found;
for (const base of ['node_modules/.pnpm', 'deepseek-harness/node_modules/.pnpm']) {
  if (!fs.existsSync(base)) continue;
  const d = fs.readdirSync(base).find((x) => x.startsWith('sharp@'));
  if (d) {
    found = path.resolve(base, d, 'node_modules/sharp/dist/index.mjs');
    break;
  }
}
if (!found) throw Error('Sharp missing');
const { default: sharp } = await import('file:///' + found.replaceAll('\\', '/'));
for (const name of ['light', 'dark', 'mono', 'white']) {
  for (const kind of ['mark', 'wordmark'])
    await sharp(`design/brand/exports/${kind}-${name}.svg`, { density: 192 })
      .png()
      .toFile(`design/brand/exports/${kind}-${name}.png`);
}
for (const size of [180, 192, 512])
  await sharp('design/brand/exports/app-icon.svg')
    .resize(size, size)
    .png()
    .toFile(`design/brand/exports/app-icon-${size}.png`);
for (const size of [16, 32])
  await sharp('design/brand/exports/favicon.svg')
    .resize(size, size)
    .png()
    .toFile(`design/brand/exports/favicon-${size}.png`);
for (const name of ['site', 'docs'])
  await sharp(`design/social/${name}-og.svg`).png().toFile(`design/social/${name}-og.png`);
for (const file of fs.readdirSync('design/illustrations').filter((name) => name.endsWith('.svg'))) {
  await sharp(`design/illustrations/${file}`)
    .png()
    .toFile(`design/illustrations/${file.replace('.svg', '.png')}`);
}
for (const [source, destination] of [
  ['design/brand/exports', 'apps/web/public/brand'],
  ['design/social', 'apps/web/public/social'],
  ['design/illustrations', 'apps/web/public/illustrations'],
]) {
  fs.mkdirSync(destination, { recursive: true });
  for (const file of fs.readdirSync(source)) {
    if (file.startsWith('wordmark-') || file === 'app-icon.svg' || file.endsWith('.ico')) continue;
    if (/\.(png|svg)$/.test(file))
      fs.copyFileSync(path.join(source, file), path.join(destination, file));
  }
}
// ICO directory embeds the actual regenerated PNGs; there is no stale green bitmap.
const icons = [16, 32].map((size) => ({
  size,
  data: fs.readFileSync(`design/brand/exports/favicon-${size}.png`),
}));
const head = Buffer.alloc(6);
head.writeUInt16LE(1, 2);
head.writeUInt16LE(icons.length, 4);
let offset = 6 + 16 * icons.length;
const directory = icons.map(({ size, data }) => {
  const row = Buffer.alloc(16);
  row[0] = size;
  row[1] = size;
  row.writeUInt16LE(1, 4);
  row.writeUInt16LE(32, 6);
  row.writeUInt32LE(data.length, 8);
  row.writeUInt32LE(offset, 12);
  offset += data.length;
  return row;
});
fs.writeFileSync(
  'design/brand/exports/favicon.ico',
  Buffer.concat([head, ...directory, ...icons.map((icon) => icon.data)]),
);
console.log('Exported and synchronized optical brand, social and geometric illustration assets.');

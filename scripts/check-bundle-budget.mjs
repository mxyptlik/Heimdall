// FE055/W13: performance and bundle budget check. Run AFTER `next build`.
//
// Sizes are measured **gzipped**, because that is what crosses the network. Raw
// byte counts overstate transfer cost substantially (a 535 KiB chunk here is
// 132 KiB gzipped) and would have hidden the real effect of the WebGL scene: the
// first version of the scene, built on react-three-fiber, produced a 237 KiB
// gzipped chunk and was rejected on that evidence in favour of three directly, which
// produced 132 KiB. Measuring raw would not have shown the difference clearly.
//
// Usage: node scripts/check-bundle-budget.mjs
import { readdirSync, statSync, existsSync, readFileSync } from 'node:fs';
import { gzipSync } from 'node:zlib';
import { join } from 'node:path';

const NEXT_STATIC = join(process.cwd(), 'apps', 'web', '.next', 'static');

/**
 * Budgets are per-page-load worst case, in kibibytes **gzipped**.
 *
 * The largest-chunk budget exists so the WebGL scene cannot quietly grow: it is
 * lazy-loaded behind a public-only boundary, so it is a separate chunk and this
 * figure is the scene's real cost, not the initial page cost.
 */
const BUDGETS = {
  /** Every JS chunk in the build. */
  totalJsKiB: 520,
  /** The single largest chunk — currently the lazily loaded WebGL scene. */
  largestChunkKiB: 170,
  /** Emitted CSS, also gzipped. */
  totalCssKiB: 30,
};

function walk(dir) {
  const out = [];
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry);
    if (statSync(full).isDirectory()) out.push(...walk(full));
    else out.push(full);
  }
  return out;
}

function gzippedKiB(file) {
  return gzipSync(readFileSync(file), { level: 9 }).length / 1024;
}

if (!existsSync(NEXT_STATIC)) {
  console.error(
    'bundle budget: apps/web/.next/static was not found. Run `pnpm --filter @heimdall/web build` first.',
  );
  process.exit(1);
}

const files = walk(NEXT_STATIC);
const jsFiles = files.filter((file) => file.endsWith('.js'));
const cssFiles = files.filter((file) => file.endsWith('.css'));

const jsSizes = jsFiles.map((file) => ({
  file,
  gzip: gzippedKiB(file),
  raw: statSync(file).size / 1024,
}));
const cssGzip = cssFiles.reduce((sum, file) => sum + gzippedKiB(file), 0);

const jsTotalKiB = jsSizes.reduce((sum, entry) => sum + entry.gzip, 0);
const largest = jsSizes.reduce((max, entry) => (entry.gzip > max.gzip ? entry : max), {
  file: '',
  gzip: 0,
  raw: 0,
});

const failures = [];
const report = [];

function check(label, value, budget) {
  const ok = value <= budget;
  report.push(
    `${ok ? 'ok  ' : 'FAIL'} ${label}: ${value.toFixed(1)} KiB gzip (budget ${budget} KiB)`,
  );
  if (!ok) failures.push(label);
}

check('total JavaScript', jsTotalKiB, BUDGETS.totalJsKiB);
check('largest JavaScript chunk', largest.gzip, BUDGETS.largestChunkKiB);
check('total CSS', cssGzip, BUDGETS.totalCssKiB);

report.push('');
report.push(`chunks: ${jsFiles.length} js, ${cssFiles.length} css`);
report.push(
  `largest chunk: ${largest.file.split(/[\\/]/).pop()} (${largest.raw.toFixed(1)} KiB raw)`,
);

for (const line of report) console.log(line);

if (failures.length > 0) {
  console.error(`\nbundle budget exceeded: ${failures.join(', ')}`);
  process.exit(1);
}

console.log('\nbundle budget: within budget.');

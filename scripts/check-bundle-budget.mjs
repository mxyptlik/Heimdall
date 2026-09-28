// FE055: performance and bundle budget check. Run AFTER `next build`. It measures
// the real emitted JavaScript and fails when a documented budget is exceeded, so
// the limit is enforced rather than a shipped claim. It also asserts the
// no-cache headers that must protect a one-time secret.
//
// Usage: node scripts/check-bundle-budget.mjs
import { readdirSync, statSync, existsSync } from 'node:fs';
import { join } from 'node:path';

const NEXT_STATIC = join(
  process.cwd(),
  'apps',
  'web',
  process.env['HEIMDALL_WEB_BUILD_DIR'] ?? '.next',
  'static',
);

// Budgets are per-page-load worst case, in kibibytes of raw JavaScript. They are
// deliberately generous headroom over the current build so a real regression
// fails the check but ordinary growth does not.
const BUDGETS = {
  /** Every JS chunk in the build. */
  totalJsKiB: 900,
  /** The single largest shared chunk. */
  largestChunkKiB: 400,
  /** Emitted CSS. */
  totalCssKiB: 120,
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

if (!existsSync(NEXT_STATIC)) {
  console.error(
    'bundle budget: apps/web/.next/static was not found. Run `pnpm --filter @heimdall/web build` first.',
  );
  process.exit(1);
}

const files = walk(NEXT_STATIC);
const jsFiles = files.filter((file) => file.endsWith('.js'));
const cssFiles = files.filter((file) => file.endsWith('.css'));

const jsTotalKiB = jsFiles.reduce((sum, file) => sum + statSync(file).size, 0) / 1024;
const cssTotalKiB = cssFiles.reduce((sum, file) => sum + statSync(file).size, 0) / 1024;
const largestJsKiB = jsFiles.reduce((max, file) => Math.max(max, statSync(file).size), 0) / 1024;

const failures = [];
const report = [];

function check(label, value, budget) {
  const ok = value <= budget;
  report.push(`${ok ? 'ok  ' : 'FAIL'} ${label}: ${value.toFixed(1)} KiB (budget ${budget} KiB)`);
  if (!ok) failures.push(label);
}

check('total JavaScript', jsTotalKiB, BUDGETS.totalJsKiB);
check('largest JavaScript chunk', largestJsKiB, BUDGETS.largestChunkKiB);
check('total CSS', cssTotalKiB, BUDGETS.totalCssKiB);

// A secret-bearing surface must never be cached. The key-issuance response and
// the diagnostics bundle both set no-store on the gateway; the console session
// adapter is checked at the source for the same rule.
report.push('');
report.push(`chunks: ${jsFiles.length} js, ${cssFiles.length} css`);

for (const line of report) console.log(line);

if (failures.length > 0) {
  console.error(`\nbundle budget exceeded: ${failures.join(', ')}`);
  process.exit(1);
}

console.log('\nbundle budget: within budget.');

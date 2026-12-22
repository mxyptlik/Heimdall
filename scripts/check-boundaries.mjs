// T001 boundary check: module imports, SDK isolation, workspace exclusion.
// Usage: node scripts/check-boundaries.mjs (exit 0 clean, exit 1 violations).
import { readFileSync, readdirSync, existsSync, statSync } from 'node:fs';
import { join, relative, dirname, resolve, sep } from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = dirname(dirname(fileURLToPath(import.meta.url)));
const failures = [];
const notes = [];

function fail(msg) {
  failures.push(msg);
}

function collectTs(dir, out = []) {
  if (!existsSync(dir)) return out;
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry);
    const st = statSync(full);
    if (st.isDirectory()) {
      if (entry === 'node_modules' || entry === 'dist') continue;
      collectTs(full, out);
    } else if ((entry.endsWith('.ts') || entry.endsWith('.tsx')) && !entry.endsWith('.d.ts')) {
      out.push(full);
    }
  }
  return out;
}

function importsOf(file) {
  const text = readFileSync(file, 'utf8');
  const found = [];
  const re = /(?:import|export)[^'"]*from\s*['"]([^'"]+)['"]/g;
  let m;
  while ((m = re.exec(text)) !== null) found.push(m[1]);
  const bare = /^\s*import\s*['"]([^'"]+)['"]/gm;
  while ((m = bare.exec(text)) !== null) found.push(m[1]);
  const dyn = /import\s*\(\s*['"]([^'"]+)['"]\s*\)/g;
  while ((m = dyn.exec(text)) !== null) found.push(m[1]);
  return found;
}

// 1. Workspace globs must exclude the upstream checkout and dependency store.
// Strip YAML comments so the exclusion note itself is not flagged.
const workspaceFile = join(ROOT, 'pnpm-workspace.yaml');
const workspaceRaw = readFileSync(workspaceFile, 'utf8');
const workspace = workspaceRaw
  .split('\n')
  .map((line) => line.split('#')[0])
  .join('\n');
for (const forbidden of ['deepseek-harness', '.pnpm-store', 'node_modules']) {
  if (workspace.includes(forbidden)) {
    fail(`pnpm-workspace.yaml must not reference '${forbidden}'`);
  }
}
for (const required of ['apps/*', 'packages/*', 'sdk/typescript', 'integrations/*']) {
  if (!workspace.includes(required))
    fail(`pnpm-workspace.yaml missing required glob '${required}'`);
}
notes.push('workspace globs exclude deepseek-harness/.pnpm-store');

// 2. .gitignore must exclude upstream, store, output, and env values.
const gitignore = readFileSync(join(ROOT, '.gitignore'), 'utf8');
for (const required of ['deepseek-harness/', '.pnpm-store/', 'node_modules/', 'dist/', '.env']) {
  if (!gitignore.includes(required)) fail(`.gitignore missing '${required}'`);
}

// 3. Gateway module public entrypoints must exist.
const modules = [
  'access',
  'catalog',
  'understanding',
  'tool-selection',
  'selection',
  'routing',
  'invocation',
  'feedback',
];
for (const mod of modules) {
  if (!existsSync(join(ROOT, 'apps/gateway/src/modules', mod, 'public.ts'))) {
    fail(`missing apps/gateway/src/modules/${mod}/public.ts`);
  }
}

// 4. Import rules.
const contractsFiles = collectTs(join(ROOT, 'packages/contracts/src'));
const consoleContractFiles = collectTs(join(ROOT, 'packages/console-contracts/src'));
const consoleClientFiles = collectTs(join(ROOT, 'packages/console-client/src'));
const uiFiles = collectTs(join(ROOT, 'packages/ui/src'));
const docsFiles = collectTs(join(ROOT, 'packages/docs/src'));
const sdkFiles = collectTs(join(ROOT, 'sdk/typescript/src'));
const connectorFiles = collectTs(join(ROOT, 'integrations/deepseek-harness/src'));
const gatewayFiles = collectTs(join(ROOT, 'apps/gateway/src'));
const webFiles = collectTs(join(ROOT, 'apps/web/src'));

function checkFiles(files, forbidden, label) {
  for (const file of files) {
    for (const spec of importsOf(file)) {
      for (const f of forbidden) {
        if (spec === f || spec.startsWith(f + '/')) {
          fail(`${label} forbidden import: ${relative(ROOT, file)} -> '${spec}'`);
        }
      }
    }
  }
}

checkFiles(
  contractsFiles,
  [
    '@heimdall/gateway',
    '@heimdall/sdk',
    '@heimdall/testkit',
    '@heimdall/dsh-connector',
    'deepseek-harness',
  ],
  'contracts',
);

checkFiles(
  sdkFiles,
  [
    '@heimdall/gateway',
    '@heimdall/testkit',
    '@heimdall/dsh-connector',
    'deepseek-harness',
    'apps/gateway',
  ],
  'sdk',
);

checkFiles(
  connectorFiles,
  ['@heimdall/gateway', '@heimdall/testkit', 'apps/gateway', 'deepseek-harness'],
  'connector',
);

checkFiles(
  gatewayFiles,
  ['@heimdall/sdk', '@heimdall/testkit', '@heimdall/dsh-connector', 'deepseek-harness'],
  'gateway',
);

// 4b. Pure domain code must not touch storage: no pg driver or platform
// database imports inside src/modules/*/domain/.
for (const file of gatewayFiles) {
  const rel = relative(join(ROOT, 'apps/gateway/src'), file).replace(/\\/g, '/');
  if (!rel.startsWith('modules/') || !rel.includes('/domain/')) continue;
  for (const spec of importsOf(file)) {
    if (spec === 'pg' || spec.startsWith('pg/') || spec.includes('/platform/')) {
      fail(`domain storage access: ${rel} -> '${spec}' (storage lives in adapters, not domain)`);
    }
  }
}

// 4c. Only the Jev adapter may import the TypeSafe SDK: production core
// stays vendor-independent behind the replaceable port.
for (const file of gatewayFiles) {
  const rel = relative(join(ROOT, 'apps/gateway/src'), file).replace(/\\/g, '/');
  if (rel === 'modules/understanding/adapters/jev.ts') continue;
  for (const spec of importsOf(file)) {
    if (spec === '@typesafe-ai/sdk' || spec.startsWith('@typesafe-ai/')) {
      fail(`typesafe import outside the Jev adapter: ${rel} -> '${spec}'`);
    }
  }
}

// 4d. The web surface is presentation-only: it must never import gateway
// internals or the upstream harness, and it consumes versioned HTTP contracts.
checkFiles(webFiles, ['@heimdall/gateway', 'deepseek-harness', 'apps/gateway'], 'web');

// 4e. Console contracts are the browser/control-plane boundary schema: they may
// depend on the inference contracts, but never on gateway internals or upstream.
checkFiles(
  consoleContractFiles,
  ['@heimdall/gateway', 'deepseek-harness', 'apps/gateway', '@heimdall/testkit'],
  'console-contracts',
);

// 4f. The console client is a browser adapter: it may depend on the console
// contracts, never on gateway internals, the testkit or the upstream harness.
checkFiles(
  consoleClientFiles,
  ['@heimdall/gateway', 'deepseek-harness', 'apps/gateway', '@heimdall/testkit'],
  'console-client',
);

// 4g. The shared UI library is presentation-only: same server-internal ban.
checkFiles(
  uiFiles,
  ['@heimdall/gateway', 'deepseek-harness', 'apps/gateway', '@heimdall/testkit'],
  'ui',
);

// 4h. The docs pipeline is build tooling: no server internals, no upstream.
checkFiles(docsFiles, ['@heimdall/gateway', 'deepseek-harness', 'apps/gateway'], 'docs');

// 5. Resolved cross-module ownership: relative imports resolve to canonical
// paths, so ordinary `../../catalog/domain/...` traversal cannot bypass the
// public-entry rule and `../../../deepseek-harness/...` cannot reach upstream.
function slash(rel) {
  return rel.split(sep).join('/');
}

function ownerOf(rootRel) {
  const path = slash(rootRel);
  let m = path.match(/^apps\/gateway\/src\/modules\/([^/]+)\/(.*)$/);
  if (m) return { area: 'gateway-module', module: m[1], rest: m[2] };
  if (path.startsWith('apps/gateway/src/platform/')) return { area: 'gateway-platform' };
  if (path.startsWith('apps/gateway/src/')) return { area: 'gateway-root' };
  if (path.startsWith('apps/web/')) return { area: 'web' };
  if (path.startsWith('sdk/')) return { area: 'sdk' };
  if (path.startsWith('packages/contracts/')) return { area: 'contracts' };
  if (path.startsWith('packages/console-contracts/')) return { area: 'console-contracts' };
  if (path.startsWith('packages/console-client/')) return { area: 'console-client' };
  if (path.startsWith('packages/ui/')) return { area: 'ui' };
  if (path.startsWith('packages/docs/')) return { area: 'docs' };
  if (path.startsWith('packages/testkit/')) return { area: 'testkit' };
  if (path.startsWith('integrations/')) return { area: 'connector' };
  if (path.startsWith('deepseek-harness/')) return { area: 'upstream' };
  if (path.includes('.pnpm-store/') || path.includes('node_modules/')) return { area: 'external' };
  return { area: 'outside' };
}

function resolveTarget(fromAbs, spec) {
  if (!spec.startsWith('.')) return null;
  const base = spec.replace(/\.js$/, '');
  for (const candidate of [
    resolve(dirname(fromAbs), `${base}.ts`),
    resolve(dirname(fromAbs), base),
  ]) {
    if (existsSync(candidate) && statSync(candidate).isFile()) return candidate;
  }
  return null;
}

function classifyResolvedImport(fromRootRel, toRootRel) {
  const from = ownerOf(fromRootRel);
  const to = ownerOf(toRootRel);
  if (to.area === 'upstream' || to.area === 'external' || to.area === 'outside') {
    return `source reaches forbidden tree: ${fromRootRel} -> ${toRootRel}`;
  }
  if (from.area === 'gateway-module' && to.area === 'gateway-module' && from.module !== to.module) {
    if (!to.rest.startsWith('public.ts')) {
      return `gateway deep import: ${fromRootRel} -> ${toRootRel} (use modules/${to.module}/public)`;
    }
  }
  if (from.area === 'gateway-platform' && to.area === 'gateway-module') {
    return `platform depends on module code: ${fromRootRel} -> ${toRootRel}`;
  }
  if (
    from.area === 'sdk' &&
    (to.area.startsWith('gateway') || to.area === 'testkit' || to.area === 'connector')
  ) {
    return `sdk escapes isolation: ${fromRootRel} -> ${toRootRel}`;
  }
  if (from.area === 'contracts' && to.area !== 'contracts') {
    return `contracts escapes its package: ${fromRootRel} -> ${toRootRel}`;
  }
  if (
    from.area === 'console-contracts' &&
    (to.area.startsWith('gateway') || to.area === 'upstream' || to.area === 'testkit')
  ) {
    return `console-contracts escapes its boundary: ${fromRootRel} -> ${toRootRel}`;
  }
  if (
    from.area === 'console-client' &&
    (to.area.startsWith('gateway') || to.area === 'upstream' || to.area === 'testkit')
  ) {
    return `console-client escapes its boundary: ${fromRootRel} -> ${toRootRel}`;
  }
  if (
    from.area === 'ui' &&
    (to.area.startsWith('gateway') || to.area === 'upstream' || to.area === 'testkit')
  ) {
    return `ui escapes its boundary: ${fromRootRel} -> ${toRootRel}`;
  }
  if (from.area === 'docs' && (to.area.startsWith('gateway') || to.area === 'upstream')) {
    return `docs escapes its boundary: ${fromRootRel} -> ${toRootRel}`;
  }
  if (from.area === 'testkit' && to.area.startsWith('gateway')) {
    return `testkit imports app internals: ${fromRootRel} -> ${toRootRel}`;
  }
  if (
    from.area === 'web' &&
    (to.area.startsWith('gateway') ||
      to.area === 'upstream' ||
      to.area === 'testkit' ||
      to.area === 'connector' ||
      to.area === 'sdk')
  ) {
    return `web escapes presentation boundary: ${fromRootRel} -> ${toRootRel}`;
  }
  return null;
}

for (const file of [
  ...contractsFiles,
  ...consoleContractFiles,
  ...consoleClientFiles,
  ...uiFiles,
  ...docsFiles,
  ...sdkFiles,
  ...connectorFiles,
  ...gatewayFiles,
  ...webFiles,
]) {
  for (const spec of importsOf(file)) {
    if (!spec.startsWith('.')) continue;
    const target = resolveTarget(file, spec);
    if (!target) continue;
    const violation = classifyResolvedImport(
      slash(relative(ROOT, file)),
      slash(relative(ROOT, target)),
    );
    if (violation) fail(violation);
  }
}

// Self-test: committed negative fixtures for the ownership classifier.
// Usage: node scripts/check-boundaries.mjs --self-test.
function runSelfTests() {
  const cases = [
    [
      'apps/gateway/src/modules/routing/application/route.ts',
      'apps/gateway/src/modules/catalog/domain/profiles.ts',
      true,
    ],
    [
      'apps/gateway/src/modules/routing/application/route.ts',
      'apps/gateway/src/modules/catalog/public.ts',
      false,
    ],
    [
      'apps/gateway/src/modules/catalog/application/publish.ts',
      'apps/gateway/src/platform/db.ts',
      false,
    ],
    ['sdk/typescript/src/index.ts', 'apps/gateway/src/main.ts', true],
    [
      'apps/gateway/src/modules/access/domain/policy.ts',
      'deepseek-harness/packages/core/index.ts',
      true,
    ],
    ['packages/contracts/src/index.ts', 'packages/contracts/src/validate.ts', false],
    ['packages/contracts/src/index.ts', 'apps/gateway/src/main.ts', true],
    [
      'packages/testkit/src/semantic.ts',
      'apps/gateway/src/modules/understanding/domain/semantic.ts',
      true,
    ],
    ['apps/web/src/app/page.tsx', 'apps/gateway/src/main.ts', true],
    ['apps/web/src/app/page.tsx', 'apps/web/src/components/brand.tsx', false],
    ['packages/console-contracts/src/index.ts', 'apps/gateway/src/main.ts', true],
    [
      'packages/console-contracts/src/index.ts',
      'packages/console-contracts/src/validate.ts',
      false,
    ],
    ['packages/console-client/src/client.ts', 'apps/gateway/src/main.ts', true],
    ['packages/console-client/src/client.ts', 'packages/console-contracts/src/index.ts', false],
    ['packages/ui/src/index.ts', 'apps/gateway/src/main.ts', true],
    ['packages/ui/src/index.ts', 'packages/ui/src/primitives.tsx', false],
    ['packages/docs/src/index.ts', 'apps/gateway/src/main.ts', true],
  ];
  let failed = 0;
  for (const [from, to, expectViolation] of cases) {
    const violation = classifyResolvedImport(from, to);
    const pass = (violation !== null) === expectViolation;
    if (!pass) {
      console.error(`self-test FAILED: ${from} -> ${to} (expected violation: ${expectViolation})`);
      failed += 1;
    }
  }
  if (failed > 0) {
    console.error(`boundary self-test: ${failed} case(s) failed`);
    process.exit(1);
  }
  console.log(`boundary self-test passed (${cases.length} cases)`);
}

if (process.argv.includes('--self-test')) {
  runSelfTests();
  process.exit(0);
}

if (failures.length > 0) {
  console.error('boundary check FAILED:');
  for (const f of failures) console.error(`  - ${f}`);
  process.exit(1);
}

console.log('boundary check passed');
for (const n of notes) console.log(`  - ${n}`);
console.log(
  `  - scanned ${contractsFiles.length + consoleContractFiles.length + consoleClientFiles.length + uiFiles.length + docsFiles.length + sdkFiles.length + connectorFiles.length + gatewayFiles.length + webFiles.length} source files`,
);

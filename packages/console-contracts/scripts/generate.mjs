// Console contract generation (FE010): single schema source -> TypeScript
// types, embedded root schema, OpenAPI components and a typed operation map.
// Deterministic: the same input bytes always produce the same output bytes
// (pinned prettier, sorted keys, byte compare in `--check`).
//
// Usage:
//   node scripts/generate.mjs            # write generated files
//   node scripts/generate.mjs --check    # exit 1 if committed files drift
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { compile } from 'json-schema-to-typescript';
import prettier from 'prettier';

const ROOT = dirname(dirname(fileURLToPath(import.meta.url)));
const SCHEMA_PATH = join(ROOT, 'src/schemas/console.v1.json');
const OPERATIONS_PATH = join(ROOT, 'src/schemas/operations.v1.json');
const SCHEMA_ID = 'https://heimdall/schemas/console/v1';
const SCHEMA_VERSION = '1';

const HEADER = `/* Generated from src/schemas/console.v1.json — do not edit. */`;

function stableStringify(value) {
  const seen = new Set();
  const sort = (node) => {
    if (Array.isArray(node)) return node.map(sort);
    if (node !== null && typeof node === 'object') {
      if (seen.has(node)) throw new Error('circular value cannot be serialized');
      seen.add(node);
      const out = {};
      for (const key of Object.keys(node).sort()) out[key] = sort(node[key]);
      seen.delete(node);
      return out;
    }
    return node;
  };
  return `${JSON.stringify(sort(value), null, 2)}\n`;
}

async function formatTs(source) {
  const config = (await prettier.resolveConfig(ROOT)) ?? {};
  return prettier.format(source, { ...config, parser: 'typescript' });
}

async function formatJson(source) {
  const config = (await prettier.resolveConfig(ROOT)) ?? {};
  return prettier.format(source, { ...config, parser: 'json' });
}

/** Rewrite internal `#/$defs/X` refs to OpenAPI `#/components/schemas/X` refs. */
function toOpenApiRefs(node) {
  if (Array.isArray(node)) return node.map(toOpenApiRefs);
  if (node !== null && typeof node === 'object') {
    const out = {};
    for (const [key, value] of Object.entries(node)) {
      out[key] =
        key === '$ref' && typeof value === 'string'
          ? value.replace('#/$defs/', '#/components/schemas/')
          : toOpenApiRefs(value);
    }
    return out;
  }
  return node;
}

export async function generate() {
  const schema = JSON.parse(readFileSync(SCHEMA_PATH, 'utf8'));
  const operations = JSON.parse(readFileSync(OPERATIONS_PATH, 'utf8'));

  const rawTypes = await compile(schema, 'console.v1.json', {
    bannerComment: `${HEADER}\nexport const CONSOLE_SCHEMA_ID = '${SCHEMA_ID}' as const;\nexport const CONSOLE_SCHEMA_VERSION = '${SCHEMA_VERSION}' as const;`,
    unreachableDefinitions: true,
    format: false,
  });
  const typesTs = await formatTs(rawTypes);

  const rootSchemaTs = await formatTs(
    `${HEADER}\nimport type { SchemaObject } from 'ajv/dist/2020.js';\nexport const CONSOLE_SCHEMA_ID = '${SCHEMA_ID}' as const;\nexport const ROOT_SCHEMA: SchemaObject = ${JSON.stringify(schema, null, 2)};\n`,
  );

  const defs = schema.$defs;
  const components = {};
  for (const name of Object.keys(defs).sort()) components[name] = toOpenApiRefs(defs[name]);
  const componentDoc = await formatJson(
    stableStringify({
      openapi: '3.1.0',
      info: { title: 'Heimdall console contracts v1', version: SCHEMA_VERSION },
      components: { schemas: components },
    }),
  );

  const operationIds = Object.values(operations.paths).flatMap((path) =>
    Object.values(path).map((op) => op.operationId),
  );
  const operationsDoc = await formatJson(
    stableStringify({
      openapi: '3.1.0',
      info: { title: 'Heimdall console operations v1', version: SCHEMA_VERSION },
      paths: toOpenApiRefs(operations.paths),
    }),
  );
  const operationIdsTs = await formatTs(
    `${HEADER}\nexport type ConsoleOperationId =\n${operationIds
      .slice()
      .sort()
      .map((id) => `  | '${id}'`)
      .join(
        '\n',
      )};\n\nexport const CONSOLE_OPERATION_IDS = ${JSON.stringify(operationIds.slice().sort(), null, 2)} as const;\n`,
  );

  return { typesTs, rootSchemaTs, componentDoc, operationsDoc, operationIdsTs };
}

export function outputPaths(outDir) {
  return {
    types: join(outDir, 'src/generated/types.ts'),
    rootSchema: join(outDir, 'src/generated/root-schema.ts'),
    operationIds: join(outDir, 'src/generated/operation-ids.ts'),
    components: join(outDir, 'openapi/components.json'),
    operations: join(outDir, 'openapi/operations.json'),
  };
}

async function main() {
  const args = process.argv.slice(2);
  const check = args.includes('--check');
  const { typesTs, rootSchemaTs, componentDoc, operationsDoc, operationIdsTs } = await generate();
  const paths = outputPaths(ROOT);
  const produced = [
    [paths.types, typesTs],
    [paths.rootSchema, rootSchemaTs],
    [paths.operationIds, operationIdsTs],
    [paths.components, componentDoc],
    [paths.operations, operationsDoc],
  ];

  if (check) {
    let drifted = false;
    for (const [path, content] of produced) {
      if (readFileSync(path, 'utf8') !== content) {
        console.error(`drifted: ${path}`);
        drifted = true;
      }
    }
    if (drifted) process.exit(1);
    console.log('console contracts up to date');
    return;
  }

  for (const [path, content] of produced) {
    mkdirSync(dirname(path), { recursive: true });
    writeFileSync(path, content);
  }
  console.log('console contracts generated');
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  await main();
}

import { describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { generate, outputPaths } from '../scripts/generate.mjs';

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..');

interface Operations {
  paths: Record<
    string,
    Record<
      string,
      {
        operationId: string;
        auth: string;
        request?: string;
        response: string;
        errors: string[];
      }
    >
  >;
}

describe('console operations integrity', () => {
  const schema = JSON.parse(readFileSync(join(ROOT, 'src/schemas/console.v1.json'), 'utf8')) as {
    $defs: Record<string, unknown>;
  };
  const operations = JSON.parse(
    readFileSync(join(ROOT, 'src/schemas/operations.v1.json'), 'utf8'),
  ) as Operations;

  it('references only defined request/response schemas', () => {
    for (const [path, methods] of Object.entries(operations.paths)) {
      for (const [method, op] of Object.entries(methods)) {
        expect(schema.$defs[op.response], `${method} ${path} response`).toBeDefined();
        if (op.request !== undefined) {
          expect(schema.$defs[op.request], `${method} ${path} request`).toBeDefined();
        }
      }
    }
  });

  it('uses only declared console error codes', () => {
    const declared = new Set((schema.$defs['consoleErrorCode'] as { enum: string[] }).enum);
    for (const [path, methods] of Object.entries(operations.paths)) {
      for (const [method, op] of Object.entries(methods)) {
        for (const code of op.errors) {
          expect(declared.has(code), `${method} ${path} error ${code}`).toBe(true);
        }
      }
    }
  });

  it('declares an auth mode and a non-empty error list for every operation', () => {
    for (const [path, methods] of Object.entries(operations.paths)) {
      for (const [method, op] of Object.entries(methods)) {
        expect(op.auth.length, `${method} ${path} auth`).toBeGreaterThan(0);
        expect(op.errors.length, `${method} ${path} errors`).toBeGreaterThan(0);
        expect(path.startsWith('/console/v1/'), `${path} prefix`).toBe(true);
      }
    }
  });

  it('has generated artifacts byte-identical to regeneration (drift check)', async () => {
    const produced = await generate();
    const paths = outputPaths(ROOT);
    const pairs: [string, string][] = [
      [paths.types, produced.typesTs],
      [paths.rootSchema, produced.rootSchemaTs],
      [paths.operationIds, produced.operationIdsTs],
      [paths.components, produced.componentDoc],
      [paths.operations, produced.operationsDoc],
    ];
    for (const [path, content] of pairs) {
      expect(readFileSync(path, 'utf8'), `drifted: ${path}`).toBe(content);
    }
    // Regeneration spawns a formatter and compiles TypeScript; under parallel
    // load the default 5 s budget is not enough on a 2-core host.
  }, 30_000);
});

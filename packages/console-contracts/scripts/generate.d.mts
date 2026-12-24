/** Types for generate.mjs, which the tests import. */
export function generate(): Promise<
  Record<'typesTs' | 'rootSchemaTs' | 'componentDoc' | 'operationsDoc' | 'operationIdsTs', string>
>;
export function outputPaths(
  outDir: string,
): Record<'types' | 'rootSchema' | 'operationIds' | 'components' | 'operations', string>;

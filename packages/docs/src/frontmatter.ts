// Trusted documentation frontmatter parsing and validation (FE014).
//
// The pipeline is trusted and authored in-repo: it never executes user content.
// Frontmatter is a deliberately small YAML subset (scalars, booleans and simple
// string lists) so the schema is enforceable without an extra dependency.

export interface DocFrontmatter {
  readonly title: string;
  readonly description: string;
  readonly slug: string;
  readonly tags: readonly string[];
  readonly version: string;
  readonly updated: string;
  readonly order: number;
  readonly private: boolean;
}

export interface ParsedFrontmatter {
  readonly attributes: Record<string, string | boolean | string[]>;
  readonly body: string;
  readonly errors: readonly string[];
}

const KEY = /^([A-Za-z][A-Za-z0-9_-]*):\s*(.*)$/;

/** Parse a leading `---` frontmatter block; returns body and raw attributes. */
export function parseFrontmatter(raw: string): ParsedFrontmatter {
  const errors: string[] = [];
  const match = raw.match(/^---\r?\n([\s\S]*?)\r?\n---\r?\n?/);
  if (!match) return { attributes: {}, body: raw, errors: ['missing frontmatter block'] };
  const lines = (match[1] as string).split(/\r?\n/);
  const attributes: Record<string, string | boolean | string[]> = {};
  let listKey: string | null = null;
  for (const line of lines) {
    if (/^\s*$/.test(line) || /^\s*#/.test(line)) continue;
    const listItem = line.match(/^\s*-\s+(.*)$/);
    if (listItem && listKey) {
      const current = attributes[listKey];
      if (Array.isArray(current)) current.push(stripQuotes((listItem[1] as string).trim()));
      continue;
    }
    const kv = line.match(KEY);
    if (!kv) {
      errors.push(`unparseable frontmatter line: ${JSON.stringify(line)}`);
      continue;
    }
    const key = kv[1] as string;
    const value = (kv[2] as string).trim();
    if (value === '') {
      attributes[key] = [];
      listKey = key;
      continue;
    }
    listKey = null;
    attributes[key] = value === 'true' ? true : value === 'false' ? false : stripQuotes(value);
  }
  return { attributes, body: raw.slice(match[0].length), errors };
}

function stripQuotes(value: string): string {
  const quoted = value.match(/^"(.*)"$/) ?? value.match(/^'(.*)'$/);
  return quoted ? (quoted[1] as string) : value;
}

const SLUG = /^[a-z0-9]+(?:[/-][a-z0-9]+)*$/;
const DATE = /^\d{4}-\d{2}-\d{2}$/;

export function validateFrontmatter(
  attributes: Record<string, string | boolean | string[]>,
  filePath: string,
): string[] {
  const errors: string[] = [];
  const require = (key: string, predicate: (v: unknown) => boolean, shape: string) => {
    const value = attributes[key];
    if (value === undefined) errors.push(`${filePath}: missing '${key}'`);
    else if (!predicate(value)) errors.push(`${filePath}: '${key}' must be ${shape}`);
  };
  require('title', (v) =>
    typeof v === 'string' && v.length > 0 && v.length <= 200, 'a non-empty string');
  require('description', (v) =>
    typeof v === 'string' && v.length >= 10 && v.length <= 300, 'a string of 10-300 chars');
  require('slug', (v) => typeof v === 'string' && SLUG.test(v), 'a lowercase slug');
  require('version', (v) =>
    typeof v === 'string' && /^v?\d+(\.\d+)*$/.test(v), 'a version like v1 or 1.2');
  require('updated', (v) => typeof v === 'string' && DATE.test(v), 'a YYYY-MM-DD date');
  require('tags', (v) => Array.isArray(v) && v.length >= 1 && v.length <= 12, '1-12 string tags');
  if (attributes['private'] !== undefined && typeof attributes['private'] !== 'boolean') {
    errors.push(`${filePath}: 'private' must be a boolean`);
  }
  if (attributes['order'] !== undefined && typeof attributes['order'] !== 'string') {
    errors.push(`${filePath}: 'order' must be a scalar number`);
  }
  return errors;
}

export function toFrontmatter(
  attributes: Record<string, string | boolean | string[]>,
  filePath: string,
): DocFrontmatter {
  const orderRaw = attributes['order'];
  return {
    title: String(attributes['title'] ?? ''),
    description: String(attributes['description'] ?? ''),
    slug: String(attributes['slug'] ?? ''),
    tags: Array.isArray(attributes['tags']) ? attributes['tags'] : [],
    version: String(attributes['version'] ?? ''),
    updated: String(attributes['updated'] ?? ''),
    order: typeof orderRaw === 'string' ? Number.parseInt(orderRaw, 10) || 0 : 0,
    private: attributes['private'] === true,
  };

  void filePath;
}

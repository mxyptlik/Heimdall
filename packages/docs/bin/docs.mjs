// Documentation pipeline entrypoint (FE014).
//
//   node bin/docs.mjs            # validate + generate
//   node bin/docs.mjs --check    # fail if generated output drifts
//
// Content is authored in-repo and trusted; this pipeline never executes user
// content or MDX. Private docs are excluded from public indexes.
import { existsSync, mkdirSync, readFileSync, readdirSync, statSync, writeFileSync } from 'node:fs';
import { dirname, join, relative } from 'node:path';
import { fileURLToPath } from 'node:url';
import {
  buildSearchIndex,
  checkLinks,
  extractHeadings,
  parseFrontmatter,
  renderLlmsTxt,
  toFrontmatter,
  validateFrontmatter,
} from '../dist/index.js';

const HERE = dirname(fileURLToPath(import.meta.url));
const PKG = join(HERE, '..');
const ROOT = join(PKG, '..', '..');
const CONTENT = join(ROOT, 'content', 'docs');
const PUBLIC = join(ROOT, 'apps', 'web', 'public');

function walk(dir, out = []) {
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry);
    if (statSync(full).isDirectory()) walk(full, out);
    else if (entry.endsWith('.md')) out.push(full);
  }
  return out;
}

function loadDocs() {
  const errors = [];
  const docs = [];
  for (const file of walk(CONTENT).sort()) {
    const rel = relative(ROOT, file).split('\\').join('/');
    const parsed = parseFrontmatter(readFileSync(file, 'utf8'));
    errors.push(...parsed.errors.map((e) => `${rel}: ${e}`));
    errors.push(...validateFrontmatter(parsed.attributes, rel));
    if (errors.length && errors.some((e) => e.startsWith(`${rel}:`))) continue;
    const frontmatter = toFrontmatter(parsed.attributes, rel);
    docs.push({
      ...frontmatter,
      file: rel,
      body: parsed.body,
      headings: extractHeadings(parsed.body),
    });
  }
  const duplicates = new Map();
  for (const doc of docs) {
    const existing = duplicates.get(doc.slug);
    if (existing) errors.push(`${doc.file}: duplicate slug '${doc.slug}' also used by ${existing}`);
    else duplicates.set(doc.slug, doc.file);
  }
  errors.push(...checkLinks(docs));
  return { docs, errors };
}

function generatedOutputs(docs) {
  const search = buildSearchIndex(docs, 'docs.v1');
  return [
    [join(PUBLIC, 'docs-search.json'), `${JSON.stringify(search, null, 2)}\n`],
    [join(PUBLIC, 'llms.txt'), renderLlmsTxt(docs)],
  ];
}

function main() {
  const check = process.argv.includes('--check');
  const { docs, errors } = loadDocs();
  if (errors.length > 0) {
    console.error('docs validation FAILED:');
    for (const error of errors) console.error(`  - ${error}`);
    process.exit(1);
  }
  const outputs = generatedOutputs(docs);
  if (check) {
    let drifted = false;
    for (const [path, content] of outputs) {
      if (!existsSync(path) || readFileSync(path, 'utf8') !== content) {
        console.error(`drifted or missing: ${relative(ROOT, path)}`);
        drifted = true;
      }
    }
    if (drifted) process.exit(1);
    console.log(`docs up to date (${docs.length} pages)`);
    return;
  }
  for (const [path, content] of outputs) {
    mkdirSync(dirname(path), { recursive: true });
    writeFileSync(path, content);
  }
  console.log(`docs generated (${docs.length} pages)`);
}

main();

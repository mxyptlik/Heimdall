// Handoff evidence only: validate documented tokens and sidecar, not application behavior.
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const root = path.resolve(__dirname, '../../../..');
const yaml = require(path.join(root, 'node_modules/.pnpm/js-yaml@4.3.2/node_modules/js-yaml'));
const app = path.join(root, 'apps/web');
const design = fs.readFileSync(path.join(app, 'DESIGN.md'), 'utf8');
const frontmatter = design.match(/^---\r?\n([\s\S]+?)\r?\n---/);
assert(frontmatter, 'Token frontmatter is required');
const tokens = yaml.load(frontmatter[1]);
for (const name of ['colors', 'typography', 'rounded', 'spacing', 'components']) {
  assert(Object.keys(tokens[name] ?? {}).length > 0, `${name} must contain real tokens`);
}
const sections = [...design.matchAll(/^## (.+)$/gm)].map((m) => m[1].trim());
assert.deepEqual(sections, [
  'Overview',
  'Colors',
  'Typography',
  'Layout',
  'Elevation & Depth',
  'Shapes',
  'Components',
  "Do's and Don'ts",
]);
const source = ['src/styles/tokens.css', 'src/components/home-hero.module.css']
  .map((file) => fs.readFileSync(path.join(app, file), 'utf8').toLowerCase())
  .join('\n');
for (const [name, value] of Object.entries(tokens.colors)) {
  assert(source.includes(value.toLowerCase()), `Color ${name} is absent from its actual source`);
}
for (const match of frontmatter[1].matchAll(/\{([\w.-]+)\}/g)) {
  let target = tokens;
  for (const key of match[1].split('.')) target = target?.[key];
  assert(target !== undefined, `Unresolved token reference ${match[1]}`);
}
const sidecar = JSON.parse(fs.readFileSync(path.join(app, '.impeccable/design.json'), 'utf8'));
assert.equal(sidecar.schemaVersion, 2);
assert(
  !sidecar.tokens,
  'Sidecar must extend frontmatter rather than duplicate v1 primitive arrays',
);
assert(sidecar.extensions && sidecar.narrative && sidecar.components?.length);
for (const component of sidecar.components) {
  assert(component.html && component.css, `Component ${component.name} must have drop-in snippets`);
  if (component.refersTo)
    assert(tokens.components[component.refersTo], `Missing component token ${component.refersTo}`);
}
console.log(
  JSON.stringify(
    {
      sections: sections.length,
      colors: Object.keys(tokens.colors).length,
      typography: Object.keys(tokens.typography).length,
      sidecarSchema: sidecar.schemaVersion,
      components: sidecar.components.length,
      result: 'passed',
    },
    null,
    2,
  ),
);

// Extract the CSS rules for a named set of classes, including their media-query
// context, so a Tailwind translation is faithful rather than guessed.
import { readFileSync } from 'node:fs';

const css = readFileSync('apps/web/src/app/globals.css', 'utf8');
const wanted = [
  'heimdall-auth-layout',
  'heimdall-auth-story',
  'heimdall-auth-wrap',
  'heimdall-docs-layout',
  'heimdall-docs-sidebar',
  'heimdall-docs-main',
  'heimdall-docs-mobile-nav',
  'heimdall-docs-desktop-nav',
  'heimdall-docs-home',
];

// Walk the file tracking the enclosing @media block (one level is enough here).
const lines = css.split(/\r?\n/);
let media = null;
let depth = 0;
let collecting = false;
let buffer = [];

for (const line of lines) {
  const trimmed = line.trim();
  if (/^@media/.test(trimmed)) {
    media = trimmed;
  }
  if (/^@media/.test(trimmed)) {
    depth = 0;
  }
  if (collecting) {
    buffer.push(line);
    depth += (line.match(/\{/g) ?? []).length;
    depth -= (line.match(/\}/g) ?? []).length;
    if (depth <= 0) {
      console.log(`/* ${media ?? 'base'} */`);
      console.log(buffer.join('\n'));
      console.log('');
      collecting = false;
      buffer = [];
    }
    continue;
  }
  if (wanted.some((name) => trimmed.startsWith(`.${name}`))) {
    collecting = true;
    buffer = [line];
    depth = (line.match(/\{/g) ?? []).length - (line.match(/\}/g) ?? []).length;
    if (depth <= 0) {
      console.log(`/* ${media ?? 'base'} */`);
      console.log(line);
      console.log('');
      collecting = false;
      buffer = [];
    }
  }
}

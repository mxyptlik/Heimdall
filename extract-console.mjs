// Extract console-shell CSS rules so the Tailwind translation is faithful.
import { readFileSync } from 'node:fs';

const css = readFileSync('apps/web/src/app/console/console.css', 'utf8');
const wanted = [
  'heimdall-console',
  'heimdall-console-sidebar',
  'heimdall-console-account',
  'heimdall-console-desktop-account',
  'heimdall-console-main',
  'heimdall-console-context',
  'heimdall-console-label',
  'heimdall-console-role',
  'heimdall-console-desktop-navigation',
  'heimdall-console-navigation',
  'heimdall-navigation-group',
];

const lines = css.split(/\r?\n/);
let buffer = [];
let depth = 0;
let collecting = false;

for (const line of lines) {
  const trimmed = line.trim();
  if (collecting) {
    buffer.push(line);
    depth += (line.match(/\{/g) ?? []).length;
    depth -= (line.match(/\}/g) ?? []).length;
    if (depth <= 0) {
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
      console.log(line);
      console.log('');
      collecting = false;
      buffer = [];
    }
  }
}

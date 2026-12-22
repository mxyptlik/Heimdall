// W08: the docs language switcher. The important properties are the honest ones:
// only real SDK languages are offered, the SSR default is readable without
// JavaScript, visibility is attribute-driven so there is no flash, and a pane
// cannot exist without real code behind it.
import { describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import {
  CODE_LANGUAGE_INIT_SCRIPT,
  CODE_LANGUAGE_INSTALL,
  CODE_LANGUAGE_LABELS,
  CODE_LANGUAGES,
  DEFAULT_CODE_LANGUAGE,
  isCodeLanguage,
} from '@/lib/code-language';

const HERE = dirname(fileURLToPath(import.meta.url));
const WEB = join(HERE, '..');

describe('docs code languages (W08)', () => {
  it('offers exactly the languages that really exist', () => {
    // Python, its async variant, TypeScript, and raw HTTP. No Go/Java/Ruby/C# and
    // no separate JavaScript SDK, because those would be fabricated capabilities.
    expect([...CODE_LANGUAGES]).toEqual(['python', 'python-async', 'typescript', 'api']);
    for (const invented of ['go', 'java', 'ruby', 'csharp', 'php', 'javascript', 'rust']) {
      expect(isCodeLanguage(invented)).toBe(false);
    }
  });

  it('labels Python async as a variant, not a separate SDK', () => {
    expect(CODE_LANGUAGE_LABELS['python-async']).toContain('Python');
    expect(CODE_LANGUAGE_LABELS['python-async']).toContain('async');
    // Raw HTTP is labelled as an API, never as an SDK.
    expect(CODE_LANGUAGE_LABELS['api']).toBe('API (HTTP)');
    expect(CODE_LANGUAGE_LABELS['api']).not.toMatch(/sdk/i);
  });

  it('states a published install command per language', () => {
    expect(CODE_LANGUAGE_INSTALL['python']).toBe('pip install heimdall-sdk');
    expect(CODE_LANGUAGE_INSTALL['typescript']).toBe('npm install @heimdall/sdk');
    // The API option has nothing to install, and says so rather than showing a
    // package name that does not exist.
    expect(CODE_LANGUAGE_INSTALL['api']).toContain('no install');
  });

  it('defaults to Python, so a reader without JavaScript sees real code', () => {
    expect(DEFAULT_CODE_LANGUAGE).toBe('python');
  });

  it('reads no credential and only the one preference key before paint', () => {
    expect(CODE_LANGUAGE_INIT_SCRIPT).toContain('heimdall.codeLanguage');
    expect(CODE_LANGUAGE_INIT_SCRIPT).toContain('try');
    // It must not touch anything else on the document.
    expect(CODE_LANGUAGE_INIT_SCRIPT).not.toMatch(/token|key|secret|session/i);
  });

  it('hides every pane by default and reveals the active language by attribute', () => {
    const css = readFileSync(join(WEB, 'src', 'styles', 'code-language.css'), 'utf8');
    expect(css).toContain('[data-code-pane]');
    expect(css).toContain('display: none');
    // The no-preference case must fall back to the SSR default language.
    expect(css).toMatch(/:root:not\(\[data-code-lang\]\) \[data-code-pane='python'\]/);
    for (const language of CODE_LANGUAGES) {
      expect(css).toContain(`[data-code-pane='${language}']`);
    }
  });

  it('is imported by the global stylesheet so the rules reach the build', () => {
    const globals = readFileSync(join(WEB, 'src', 'app', 'globals.css'), 'utf8');
    expect(globals).toContain('code-language.css');
  });

  it('renders every pane in the component so all code is in the SSR HTML', () => {
    const source = readFileSync(join(WEB, 'src', 'components', 'code-panes.tsx'), 'utf8');
    // One pane element per sample, not a single element whose content is swapped.
    expect(source).toContain('data-code-pane={sample.language}');
    // And a real tablist with keyboard handling.
    expect(source).toContain('role="tablist"');
    expect(source).toContain("'ArrowRight'");
    expect(source).toContain('aria-selected');
  });

  it('persists the choice in local storage rather than the URL', () => {
    const source = readFileSync(join(WEB, 'src', 'components', 'code-panes.tsx'), 'utf8');
    // Documented choice: a query string would force dynamic rendering or disturb
    // fragment links on statically rendered docs.
    expect(source).toContain('localStorage.setItem');
    expect(source).not.toContain('useSearchParams');
    expect(source).not.toContain('router.replace');
  });
});

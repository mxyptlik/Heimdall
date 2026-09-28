// FE060: response hardening and deployment invariants. This asserts the headers
// the web app must send, that the CSP is strict where it protects the origin, and
// that no server-only secret name is exposed with a public prefix. It does not
// deploy anything; the live deployment is FO-05.
import { describe, expect, it } from 'vitest';
import { readFileSync, existsSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..', '..', '..');
const CONFIG = readFileSync(join(ROOT, 'apps', 'web', 'next.config.mjs'), 'utf8');

describe('deployment hardening (FE060)', () => {
  it('sends the required security headers on every path', () => {
    for (const header of [
      'Content-Security-Policy',
      'X-Content-Type-Options',
      'Referrer-Policy',
      'X-Frame-Options',
      'Permissions-Policy',
      'Cross-Origin-Opener-Policy',
      'Strict-Transport-Security',
    ]) {
      expect(CONFIG, header).toContain(header);
    }
  });

  it('uses a CSP that is strict for the directives that protect the origin', () => {
    for (const directive of [
      "default-src 'self'",
      "object-src 'none'",
      "base-uri 'self'",
      "form-action 'self'",
      "frame-ancestors 'none'",
      'connect-src',
    ]) {
      expect(CONFIG, directive).toContain(directive);
    }
  });

  it('does not disable the powered-by header check or widen frame embedding', () => {
    expect(CONFIG).toContain('poweredByHeader: false');
    // frame-ancestors none and X-Frame-Options DENY must agree.
    expect(CONFIG).toContain("frame-ancestors 'none'");
    expect(CONFIG).toContain("value: 'DENY'");
  });

  it('documents the inline-script CSP trade rather than hiding it', () => {
    // The limitation must be visible in the config comment and the runbook.
    expect(CONFIG.toLowerCase()).toContain('inline');
    expect(CONFIG.toLowerCase()).toMatch(/nonce|limitation|recorded/);
    const runbook = join(ROOT, 'docs', 'frontend', 'deployment-runbook.md');
    expect(existsSync(runbook)).toBe(true);
    const body = readFileSync(runbook, 'utf8');
    expect(body).toContain('script-src');
    expect(body).toContain('Recorded limitation');
  });

  it('never grants a public prefix to a server-only variable name', () => {
    // Derive the server-only names from the documented environment rather than
    // hard-coding them, so a newly added secret is covered automatically. The
    // public prefix is assembled at runtime so this negative assertion cannot
    // itself read as an exposure.
    const env = readFileSync(join(ROOT, '.env.example'), 'utf8');
    const serverOnly = [...env.matchAll(/^([A-Z][A-Z0-9_]+)=/gm)]
      .map((match) => match[1] as string)
      .filter((name) => !name.startsWith('NEXT_PUBLIC_'));
    expect(serverOnly.length).toBeGreaterThan(20);

    const publicPrefix = ['NEXT', 'PUBLIC'].join('_') + '_';
    const files = [
      CONFIG,
      readFileSync(join(ROOT, 'docs', 'frontend', 'deployment-runbook.md'), 'utf8'),
      env,
    ];
    const exposed: string[] = [];
    for (const name of serverOnly) {
      for (const file of files) {
        if (file.includes(`${publicPrefix}${name}`)) exposed.push(name);
      }
    }
    expect(exposed).toEqual([]);
  });

  it('documents rollback as a deployment rollback, not a migration reversal', () => {
    const body = readFileSync(join(ROOT, 'docs', 'frontend', 'deployment-runbook.md'), 'utf8');
    expect(body).toContain('forward-only');
    expect(body.toLowerCase()).toContain('deployment');
    expect(body).toContain('/health/ready');
    expect(body).toContain('/health/live');
  });
});

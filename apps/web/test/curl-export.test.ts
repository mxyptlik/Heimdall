import { spawnSync } from 'node:child_process';
import { mkdtempSync, readFileSync, writeFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import { routeCurl, routePayload } from '../src/lib/request-examples';

describe('exported Git Bash route command', () => {
  it('executes the exact command with quoted user content and no real network call', () => {
    const directory = mkdtempSync(join(tmpdir(), 'heimdall-curl-'));
    const script = join(directory, 'example.sh');
    const capture = join(directory, 'arguments.txt').replaceAll('\\', '/');
    const request = {
      applicationProfile: 'chat',
      policyRef: 'policy-visual',
      prompt: "Explain 'quotes', $HOME, $(touch forbidden), `commands` and\nnewlines.",
    };
    // A shell function shadows curl; the exported command itself stays verbatim.
    writeFileSync(
      script,
      `curl() { printf '%s\\0' "$@" > "$HEIMDALL_CAPTURE_PATH"; }\n${routeCurl(request)}\n`,
      'utf8',
    );
    try {
      const bash = process.platform === 'win32' ? 'C:/Program Files/Git/bin/bash.exe' : 'bash';
      const result = spawnSync(bash, [script.replaceAll('\\', '/')], {
        encoding: 'utf8',
        env: {
          NODE_ENV: 'test',
          PATH: process.env.PATH ?? '',
          SYSTEMROOT: process.env.SYSTEMROOT ?? '',
          HEIMDALL_BASE_URL: 'https://gateway.example.test',
          HEIMDALL_API_KEY: 'disposable-fixture',
          HEIMDALL_CAPTURE_PATH: capture,
        },
      });
      expect(result.error).toBeUndefined();
      expect(result.status, result.stderr).toBe(0);
      const args = readFileSync(capture, 'utf8').split('\0').filter(Boolean);
      expect(args[0]).toBe('https://gateway.example.test/v1/routes');
      expect(args).toContain('Authorization: Bearer disposable-fixture');
      expect(JSON.parse(args[args.indexOf('-d') + 1]!)).toEqual(routePayload(request));
    } finally {
      rmSync(directory, { recursive: true, force: true });
    }
  });
});

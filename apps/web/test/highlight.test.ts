// W08: syntax highlighting. The properties that matter are losslessness and
// safety — colouring must never alter a sample, and a sample must never become
// markup. Both are asserted directly, including on adversarial input.
import { describe, expect, it } from 'vitest';
import { highlight, TOKEN_CLASS } from '@/lib/highlight';

/** The contract that makes highlighting safe to ship. */
function rejoin(code: string, language: string): string {
  return highlight(code, language)
    .map((token) => token.text)
    .join('');
}

describe('syntax highlighting (W08)', () => {
  it('is lossless for every supported language', () => {
    const samples: Record<string, string> = {
      python: `import os\n# comment\nclient = HeimdallClient(base_url=os.environ["X"])\nprint(client.invoke({"status": "completed"}))`,
      typescript: `const r = await client.invoke({ profile: 'chat' }); // note\nif (!r.ok) throw new Error("failed");`,
      bash: `pip install heimdall-sdk\nnpm install @heimdall/sdk`,
    };
    for (const [language, code] of Object.entries(samples)) {
      expect(rejoin(code, language), language).toBe(code);
    }
  });

  it('is lossless on adversarial input', () => {
    const nasty = [
      'unterminated "string at end of line\nnext line',
      "triple = '''unterminated",
      'a # comment at the very end without newline',
      '<script>alert(1)</script>',
      '',
      '   ',
      '\n\n\n',
      'emoji 🎯 and accents é ü in a "string"',
      'a\\"escaped\\"quote',
      '0x1F 1e10 3.14 .5 v1.2.3',
    ];
    for (const code of nasty) {
      expect(rejoin(code, 'python'), code).toBe(code);
      expect(rejoin(code, 'typescript'), code).toBe(code);
    }
  });

  it('marks keywords, strings, comments and numbers', () => {
    const tokens = highlight('import os\nx = "hi"  # trailing\nn = 42', 'python');
    const kinds = tokens.map((token) => token.kind);
    expect(kinds).toContain('keyword');
    expect(kinds).toContain('string');
    expect(kinds).toContain('comment');
    expect(kinds).toContain('number');
  });

  it('does not colour part of an identifier as a number', () => {
    // `v1` and `heimdall-sdk` must stay plain: colouring their digits would look
    // like a mistake and mislead a reader about the token.
    const tokens = highlight('heimdall-sdk v1.2.3', 'bash');
    expect(tokens.every((token) => token.kind === 'plain')).toBe(true);
  });

  it('falls back to one plain token for an unknown language', () => {
    const code = 'SELECT * FROM t;';
    const tokens = highlight(code, 'sql');
    expect(tokens).toEqual([{ text: code, kind: 'plain' }]);
    // And never produces HTML for it either.
    expect(JSON.stringify(tokens)).not.toContain('<span');
  });

  it('emits spans for markup-looking input rather than interpreting it', () => {
    const code = '<script>alert(1)</script>';
    const tokens = highlight(code, 'python');
    // Every character is in a token, and no token is a tag we generated.
    expect(rejoin(code, 'python')).toBe(code);
    for (const token of tokens) {
      expect(token.kind).not.toBe('html');
    }
  });

  it('gives every token kind a class so nothing renders unstyled by accident', () => {
    for (const kind of ['plain', 'comment', 'string', 'keyword', 'number'] as const) {
      expect(TOKEN_CLASS[kind]).toBeTypeOf('string');
    }
    // `plain` is intentionally empty; the rest must carry a colour.
    for (const kind of ['comment', 'string', 'keyword', 'number'] as const) {
      expect(TOKEN_CLASS[kind].length).toBeGreaterThan(0);
    }
  });
});

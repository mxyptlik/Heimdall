/**
 * Minimal syntax tokeniser for the documented languages (W08).
 *
 * Written first-party on purpose. A general highlighter is a large dependency
 * whose grammar set we would use a fraction of, and the languages here are three:
 * Python (including its async variant), TypeScript, and shell for install lines.
 *
 * The contract that matters:
 *
 * 1. **No text is lost or reordered.** The concatenation of every token's text is
 *    exactly the input, so highlighting can never silently change a code sample.
 * 2. **No HTML is produced.** Tokens are rendered as React elements, so a code
 *    sample containing `<script>` is inert text, not markup.
 * 3. **Unknown languages fall back to one plain token** rather than guessing.
 */

export type TokenKind = 'plain' | 'comment' | 'string' | 'keyword' | 'number';

export interface Token {
  readonly text: string;
  readonly kind: TokenKind;
}

type Language = 'python' | 'typescript' | 'shell';

const KEYWORDS: Record<Language, readonly string[]> = {
  python: [
    'and',
    'as',
    'assert',
    'async',
    'await',
    'break',
    'class',
    'continue',
    'def',
    'del',
    'elif',
    'else',
    'except',
    'False',
    'finally',
    'for',
    'from',
    'global',
    'if',
    'import',
    'in',
    'is',
    'lambda',
    'None',
    'nonlocal',
    'not',
    'or',
    'pass',
    'raise',
    'return',
    'True',
    'try',
    'while',
    'with',
    'yield',
  ],
  typescript: [
    'async',
    'await',
    'break',
    'case',
    'catch',
    'class',
    'const',
    'continue',
    'default',
    'delete',
    'do',
    'else',
    'enum',
    'export',
    'extends',
    'false',
    'finally',
    'for',
    'from',
    'function',
    'if',
    'implements',
    'import',
    'in',
    'instanceof',
    'interface',
    'let',
    'new',
    'null',
    'of',
    'return',
    'super',
    'switch',
    'this',
    'throw',
    'true',
    'try',
    'type',
    'typeof',
    'undefined',
    'var',
    'void',
    'while',
    'yield',
  ],
  shell: ['cd', 'echo', 'export', 'npm', 'pip', 'pnpm', 'python', 'set'],
};

const KEYWORD_SETS: Record<Language, ReadonlySet<string>> = {
  python: new Set(KEYWORDS.python),
  typescript: new Set(KEYWORDS.typescript),
  shell: new Set(KEYWORDS.shell),
};

function resolveLanguage(language: string): Language | null {
  const lowered = language.toLowerCase();
  if (lowered.startsWith('python')) return 'python';
  if (lowered.startsWith('typescript') || lowered === 'ts') return 'typescript';
  if (['bash', 'sh', 'shell', 'console'].includes(lowered)) return 'shell';
  return null;
}

/**
 * Tokenise `code`. The scan is single-pass and every character is accounted for:
 * a span that matches nothing is emitted as `plain`, so no gap can appear.
 */
export function highlight(code: string, language: string): Token[] {
  const resolved = resolveLanguage(language);
  if (resolved === null) return code.length === 0 ? [] : [{ text: code, kind: 'plain' }];

  const keywords = KEYWORD_SETS[resolved];
  const tokens: Token[] = [];
  let plain = '';
  let i = 0;

  const pushPlain = () => {
    if (plain.length > 0) {
      tokens.push({ text: plain, kind: 'plain' });
      plain = '';
    }
  };
  const push = (text: string, kind: TokenKind) => {
    pushPlain();
    tokens.push({ text, kind });
  };

  while (i < code.length) {
    const char = code[i] as string;
    const next = code[i + 1];

    // Comments. Python and shell use `#`; TypeScript uses `//`.
    if (char === '#' && resolved !== 'typescript') {
      const end = code.indexOf('\n', i);
      const stop = end === -1 ? code.length : end;
      push(code.slice(i, stop), 'comment');
      i = stop;
      continue;
    }
    if (char === '/' && next === '/' && resolved === 'typescript') {
      const end = code.indexOf('\n', i);
      const stop = end === -1 ? code.length : end;
      push(code.slice(i, stop), 'comment');
      i = stop;
      continue;
    }

    // Strings, including Python's triple quotes.
    if (char === '"' || char === "'") {
      const triple = code.startsWith(char.repeat(3), i);
      const quote = triple ? char.repeat(3) : char;
      const start = i;
      i += quote.length;
      while (i < code.length) {
        if (code[i] === '\\') {
          i += 2;
          continue;
        }
        if (code.startsWith(quote, i)) {
          i += quote.length;
          break;
        }
        // An unterminated single-quoted string ends at the line.
        if (!triple && code[i] === '\n') break;
        i += 1;
      }
      push(code.slice(start, Math.min(i, code.length)), 'string');
      continue;
    }

    // Numbers, but only when they start a token so `v1` and `heimdall-sdk` are not
    // partly coloured.
    if (/[0-9]/.test(char)) {
      const previous = i === 0 ? '' : (code[i - 1] as string);
      if (!/[A-Za-z0-9_.-]/.test(previous)) {
        const start = i;
        while (i < code.length && /[0-9._eE+-]/.test(code[i] as string)) i += 1;
        push(code.slice(start, i), 'number');
        continue;
      }
    }

    // Identifiers, so keywords can be recognised.
    if (/[A-Za-z_]/.test(char)) {
      const start = i;
      while (i < code.length && /[A-Za-z0-9_]/.test(code[i] as string)) i += 1;
      const word = code.slice(start, i);
      if (keywords.has(word)) push(word, 'keyword');
      else plain += word;
      continue;
    }

    plain += char;
    i += 1;
  }

  pushPlain();
  return tokens;
}

/** Tailwind classes per token kind, chosen to stay legible in both themes. */
export const TOKEN_CLASS: Record<TokenKind, string> = {
  plain: '',
  comment: 'text-muted italic',
  string: 'text-[#66529a] dark:text-[#b9a7e6]',
  keyword: 'text-accent font-semibold',
  number: 'text-[#a8430f] dark:text-brand-orange',
};

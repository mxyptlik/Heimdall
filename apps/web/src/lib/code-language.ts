/**
 * Documentation code-language model (W08).
 *
 * Four labels, and only these four:
 *
 * - `python`       — the official OpenAI client for Python
 * - `python-async` — a **variant** of Python, not a separate language
 * - `typescript`   — the official OpenAI client for TypeScript
 * - `api`          — raw HTTP/cURL, explicitly **not** an SDK
 *
 * There are no tested examples for Go, Java, Ruby or C#. The
 * switcher must never offer one, because a tab that cannot show real code is a
 * fabricated capability.
 */

export const CODE_LANGUAGES = ['python', 'python-async', 'typescript', 'api'] as const;

export type CodeLanguage = (typeof CODE_LANGUAGES)[number];

/** The language a page shows before any preference is applied. */
export const DEFAULT_CODE_LANGUAGE: CodeLanguage = 'python';

export function isCodeLanguage(value: unknown): value is CodeLanguage {
  return typeof value === 'string' && (CODE_LANGUAGES as readonly string[]).includes(value);
}

/** Storage key for the reader's language preference. Never a credential. */
export const CODE_LANGUAGE_STORAGE_KEY = 'heimdall.codeLanguage';

/** The `data-` attribute the stylesheet keys visibility off. */
export const CODE_LANGUAGE_ATTRIBUTE = 'data-code-lang';

export const CODE_LANGUAGE_LABELS: Record<CodeLanguage, string> = {
  python: 'Python',
  'python-async': 'Python (async)',
  typescript: 'TypeScript',
  api: 'API (HTTP)',
};

/** Install command per language. The API has nothing to install. */
export const CODE_LANGUAGE_INSTALL: Record<CodeLanguage, string> = {
  python: 'pip install openai',
  'python-async': 'pip install openai',
  typescript: 'npm install openai',
  api: 'curl — no install required',
};

/**
 * The inline script that applies a stored preference **before first paint**.
 *
 * Without it, a reader who prefers TypeScript would see the Python pane for one
 * frame. The script is deliberately tiny, reads nothing but the one preference key,
 * and never fails loudly: a blocked or unavailable `localStorage` simply leaves the
 * default in place.
 */
export const CODE_LANGUAGE_INIT_SCRIPT = `(function(){try{var v=localStorage.getItem(${JSON.stringify(
  CODE_LANGUAGE_STORAGE_KEY,
)});if(v==='python'||v==='python-async'||v==='typescript'||v==='api'){document.documentElement.setAttribute(${JSON.stringify(
  CODE_LANGUAGE_ATTRIBUTE,
)},v);}}catch(e){}})();`;

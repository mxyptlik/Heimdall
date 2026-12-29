/** Where this website lives. Search engines and link previews need the full address. */
export const SITE_URL = new URL(process.env['HEIMDALL_SITE_URL'] ?? 'http://localhost:3000').origin;

export const REPO_URL = 'https://github.com/mxyptlik/Heimdall';
export const ISSUES_URL = `${REPO_URL}/issues`;

/** The official clients Heimdall is used with. */
export const SDK_INSTALL = {
  python: 'pip install openai',
  typescript: 'npm install openai',
} as const;

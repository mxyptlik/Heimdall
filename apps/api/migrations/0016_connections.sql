-- Provider accounts a workspace connects. Credentials are stored encrypted, never in clear text.
CREATE TABLE core.connections (
  id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id text NOT NULL REFERENCES core.workspaces (id) ON DELETE CASCADE,
  provider     text NOT NULL CHECK (provider IN (
    'openrouter', 'opencode-go', 'opencode-zen', 'openai', 'anthropic',
    'google-ai-studio', 'vercel'
  )),
  label        text NOT NULL DEFAULT '' CHECK (char_length(label) <= 100),
  credential   text NOT NULL CHECK (credential <> ''),
  ending       text NOT NULL DEFAULT '' CHECK (char_length(ending) <= 8),
  -- Only a paid connection uses this. It starts on so a connected account is used when a plan ends.
  auto_switch  boolean NOT NULL DEFAULT true,
  enabled      boolean NOT NULL DEFAULT true,
  position     integer NOT NULL DEFAULT 0,
  created_by   uuid REFERENCES core.accounts (id),
  created_at   timestamptz NOT NULL DEFAULT now(),
  updated_at   timestamptz NOT NULL DEFAULT now(),
  UNIQUE (workspace_id, provider)
);
CREATE INDEX connections_workspace ON core.connections (workspace_id, position, created_at);

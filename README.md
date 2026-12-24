# Heimdall

Heimdall sits between an AI agent and the models it uses. It looks at the work the agent is doing, picks the best value model for it, and stays on that model until the work changes. It works with any agent that can use the OpenAI or Anthropic format.

**This is an early version. It is not hosted anywhere, and we have not yet shown that it saves money or gives better answers.** What has been tested, and how, is in the [build plan](docs/build-plan.md).

## What works

- **Any agent can connect**, with streaming, tools and images, through OpenAI Chat, OpenAI Responses or Anthropic Messages.
- **It chooses a model for the kind of work**, keeps it for the whole task, and moves to another if that one is down.
- **You decide which models it may use**, and whether to aim for best, balanced or cheapest.
- **Spending caps that hold** with many requests at once, and a receipt for every request saying what was chosen, why and what it cost.
- **Teams** with their own keys, limits and members.

## What does not work yet

- Most console and admin pages still use the old TypeScript gateway. Only the workspace pages use the new server.
- It notices few failures by itself, does not move stuck work to another model, and does not learn from results yet.
- One server on a small two-core computer chooses about 10 times a second. When far more arrive at once, it answers slowly or says it is busy (503), and picks without reading the kind of work.

## Run it

You need [uv](https://docs.astral.sh/uv/), PostgreSQL 16 and an [OpenRouter](https://openrouter.ai) key. Set the [required settings](apps/api/README.md#settings), then:

```bash
cd apps/api
uv sync
uv run python -m heimdall_api
```

Then [connect your agent](apps/api/README.md#connect-an-agent). The full guide is the [API guide](apps/api/README.md).

## What is where

| Folder                            | What it is                                                                                   |
| --------------------------------- | -------------------------------------------------------------------------------------------- |
| [apps/api](apps/api)              | The Heimdall server, in Python with FastAPI. Work happens here                               |
| [apps/web](apps/web)              | The website and console, in TypeScript                                                       |
| [apps/gateway](apps/gateway)      | The old TypeScript gateway. Kept because the console still uses it, and no longer extended   |
| `packages`, `sdk`, `integrations` | Shared contracts, client libraries and connectors made for the old gateway                   |
| [docs](docs)                      | [Design](docs/redesign.md), [plan](docs/build-plan.md), [checks and releases](docs/ci-cd.md) |

To work on the website or the old gateway, use Node 24 and pnpm: `pnpm install --frozen-lockfile`, then `pnpm typecheck` and `pnpm test`. On Windows, see the [startup guide](docs/local-development-git-bash.md). Copy `.env.example` to `.env` for your own keys, and never commit it.

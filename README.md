# Heimdall

Heimdall sits between an AI agent and the models it uses. It looks at the work the agent is doing, picks the best value model for it, and stays on that model until the work changes. It works with any agent that can use the OpenAI or Anthropic format.

**This is an early version. It is not hosted anywhere, and we have not yet shown that it saves money or gives better answers.** What has been tested, and how, is in the [build plan](docs/build-plan.md).

## What works

- **Any agent can connect**, with streaming, tools and images, through OpenAI Chat, OpenAI Responses or Anthropic Messages.
- **It chooses a model for the kind of work**, keeps it for the whole task, and moves to another if that one is down.
- **You decide which models it may use**, and whether to aim for best, balanced or cheapest.
- **Spending caps that hold** with many requests at once, and a receipt for every request saying what was chosen, why and what it cost.
- **Teams** with their own keys and members. Each key has its own spending limit, models, permissions and expiry.
- **A log of requests** showing which key asked, which model answered, why and what it cost.

## What does not work yet

- The pages under `/console` and `/admin` were made for the old gateway, which is gone, so they do not work until they are connected to the new server. The `/workspaces` pages do.
- It notices few failures by itself, does not move stuck work to another model, and does not learn from results yet.
- When far more requests arrive than one server can handle, it answers slowly or says it is busy (503). In a test with 200 people at once on a small two-core computer, half got their answer within 5.6 seconds.

## Run it

You need [uv](https://docs.astral.sh/uv/), PostgreSQL 16 and an [OpenRouter](https://openrouter.ai) key. Set the [required settings](apps/api/README.md#settings), then:

```bash
cd apps/api
uv sync
uv run python -m heimdall_api
```

Then [connect your agent](apps/api/README.md#connect-an-agent). The full guide is the [API guide](apps/api/README.md).

## What is where

| Folder               | What it is                                                                                   |
| -------------------- | -------------------------------------------------------------------------------------------- |
| [apps/api](apps/api) | The Heimdall server, in Python with FastAPI. Work happens here                               |
| [apps/web](apps/web) | The website and console, in TypeScript                                                       |
| `packages`           | Shared parts of the website and console                                                      |
| `content`, `design`  | The public guides and examples, and the brand files                                          |
| [docs](docs)         | [Design](docs/redesign.md), [plan](docs/build-plan.md), [checks and releases](docs/ci-cd.md) |

To work on the website, use Node 24 and pnpm: `pnpm install --frozen-lockfile`, then `pnpm --filter @heimdall/web dev`. `pnpm run ci` runs every website check.

The first version was a TypeScript gateway. Its code is at the git tag `old-typescript`, and its documents are in [docs/history](docs/history/README.md).

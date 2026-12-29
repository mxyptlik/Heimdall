# One schema for every provider's models

Written 2026-12-24, from every field that OpenRouter, OpenCode Go and Zen, Anthropic, OpenAI, Google AI Studio, Vercel, Requesty, DeepInfra and models.dev (330 providers, 10,803 entries) really send.

## The idea

A model and an offer are different things.

- **The card** (`scorecard.json`) says what a model is and how well it does each kind of work. There is one for each model, whoever sells it.
- **The offer** (`apps/api/src/heimdall_api/offer.py`, Pydantic) says how one connection sells it: its id there, price, limits, efforts, formats, privacy and plan allowance. One model can have many.

An offer is tied to its card by a match. The router needs both: the card for quality, the offer for what is possible and what it costs. `as_card` puts them together in the shape the router reads now, so the router does not change.

## Required and optional

Required: the connection, the model's id there, its name, its kind, and when it was read. A model without one of these is left out and reported. `Offer.kind` is one of `chat`, `decision`, `image`, `video`, `speech`, `transcription`, `realtime` or `other`; embedders and rerankers are outside Heimdall's chat-routing objective and are skipped by readers with a recorded reason.

All else is optional, and unknown stays unknown. Whether a model may be _used_ is a separate question that the router's own rules answer: today it needs a window, an answer limit and a price.

## Why prices are a list

Providers charge by prompt length, hour, speed, region, batch, cache time, image, second or search. Each is one line: what, how much, per what, and when it applies. A new way of charging is a new line, not a new field. A plan has allowances, and its prices say how fast they are used up.

## Rules for readers

1. One small reader for each source turns its reply into offers. Nothing else knows that source's field names.
2. A reader never guesses. Zero windows, prices of -1 and dates of 1970 mean unknown.
3. The provider's own word wins. models.dev only fills gaps, and `sources` says so.
4. A field no reader knows is named in `not_understood`, so new data is noticed and not lost.
5. One bad entry is skipped and reported. The others are kept.

## Keeping up to date

- Heimdall reads each list again at a set time, hourly unless changed, and whenever someone asks for a refresh. With several processes only one does it.
- It keeps the first and last time each offer was seen, and a log of changes: new, changed, gone, back.
- A model must be missing from two readings in a row before it counts as gone. A reading that fails, or has lost more than half its models, changes nothing.
- A new model can be used by name at once. It is not chosen by itself until it has scores, or a match to a model that has.

## Not yet

Pages in the web app for connecting provider accounts and showing plan usage. Storing people's own provider keys is now built with encryption (`core.connections`, migration `0016`, `connections.py`) and needs `HEIMDALL_CONNECTION_SECRET` (at least 32 characters). Sign-in with a ChatGPT plan is not planned and not supported, and neither are Claude Pro/Max subscription credentials; see the subscription decisions in `docs/connection-routing.md`.

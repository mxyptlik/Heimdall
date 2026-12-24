# One model, many places to get it

Written 2026-12-24, from the user's request. A design, not built yet. It builds on the schema with cards and offers.

## What the user sees

Each model once. Behind it, the connections that can serve it. Nobody has to choose a connection. A page shows each connection with how much is used and when it renews, and an answer's receipt says which connection was used and why.

## How a connection is chosen

1. Rule out connections that cannot serve this request: refused, resting, used up, too small a window, a missing ability, or against the customer's privacy rule.
2. A model's cost is what it costs through its best remaining connection. The usual best-value rule then picks the model.
3. Among that model's connections, take the first that applies:
   - the one this conversation is on, because its cache is there;
   - a plan with allowance left, and of several the one that renews soonest, since what is unused is lost;
   - the cheapest one that is paid by use.
4. If it turns out to be used up, mark it until it renews and send the same request, for the same model, through the next one. Only before any of the answer has arrived, and only when the first call certainly cost nothing.

A user can put connections in their own order or turn one off for a model.

## How we know what is left

| Connection     | What it tells us                                                                                |
| -------------- | ----------------------------------------------------------------------------------------------- |
| OpenCode Go    | An endpoint gives the share used and the renewal time for the 5-hour, weekly and monthly limits |
| ChatGPT plan   | An error when a limit is reached. Its docs say not to work out a renewal time from that error   |
| Anthropic key  | An error, with how long to wait for a rate limit. None for a spending limit                     |
| OpenRouter key | To be checked                                                                                   |

Where the renewal time is unknown, try again now and then with growing waits, and show "unknown", not a guess.

## Not the same thing twice

Offers of one model can differ in window, price, privacy and how it is run. Each keeps its own facts. Two offers count as one model only when they match the same card, so a wrong match would send a request to a different model. No match is safer.

## When a plan runs out

Decided by the user on 2026-12-24: **switching to a paid connection is on by default.** Someone who connects a pay-as-you-go account means to use it.

- While connecting one, the page says so in plain words, with the switch beside it: "When your plan runs out, Heimdall carries on with this account, and you pay for what it uses. You can turn this off here or later in Settings."
- The switch belongs to each paid connection. When it is off, that connection is used only if the user names it.
- The spending cap always holds, switched on or not.
- The usage page and the receipt show when a request went to a paid connection because a plan had run out.
- When the plan renews, new conversations use it again. One already under way moves back only if that is worth losing its cache.

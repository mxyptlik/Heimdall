THIS TASK is not in docs/speed-plan.md; read only that file's "Rules for every task", which hold here too. The design is `docs/model-schema.md` and the contract is `apps/api/src/heimdall_api/offer.py`: read both twice. You may NOT edit either. If real data does not fit the schema, do not bend the data and do not work around it: say so in the report with the example. That is one of the most useful things you can find.

Quality: small typed functions with one job each, no copy and paste between modules, no `Any` past the edge where JSON is read, no broad `except Exception`, no clever tricks. The reviewer will send back code that is long for no reason.

Saved real replies, downloaded today, in `/workspaces/Heimdall/.agents/samples/`: openrouter.json, opencode-go.json, zen.json, vercel.json, requesty.json, deepinfra.json, models-dev.json (four providers). You have no internet. Tests must not depend on that folder: put small real excerpts (3 to 6 entries each, chosen for their odd shapes) in the tests.

The first round ran out of time. What follows is its brief; the review's findings come after it.

YOUR TASK: the readers. Files: new package `src/heimdall_api/sources/` (`__init__.py`, `openrouter.py`, `opencode.py` for both Go and Zen, `vercel.py`, `models_dev.py`, `anthropic.py`, and one small module of shared helpers), new `src/heimdall_api/offer_card.py`, new `tests/test_sources.py` and `tests/test_offer_card.py`.

1. Each reader is a pure function: parsed JSON and the time it was read in, `Reading` out: a frozen dataclass with `offers: tuple[Offer, ...]` and `skipped: tuple[tuple[str, str], ...]` (id and plain reason). No network in readers. `sources/__init__.py` holds one table: connection name, public list address, reader. Anthropic's needs a key, so its address is there but marked as needing one. Its reply has no sample; the shape is in `/workspaces/Heimdall/.agents/samples/anthropic.md`.
2. Survey the WHOLE sample before writing a reader. Every field path in it must be either read into the schema or listed in one constant of deliberately ignored paths with a short reason (descriptions, SDK package names, "object"). Anything else goes into `not_understood`. A test proves that a made-up new field shows up there.
3. Money: Decimal from the text of the number (parse with `parse_float=Decimal`), never through float. OpenRouter and Vercel give dollars per token; OpenCode and models.dev per million. OpenRouter's `utc_start` 1500 means 15:00. OpenCode's `multipliers` have a `factor` and a `when`: turn each into full price lines for the text, cache and context prices it changes. If two conditions can hold together (long prompt during peak hours), write the combined line too. An unknown kind of `when` means that the line is left out and named in `not_understood`, never a price without its condition.
4. Unknown stays None: window 0, output 0 or 1 where it is plainly a filler, price -1, date 1970, empty text. A price of 0 is real and means free.
5. OpenCode Go is a plan: `paid_by="plan"`, allowances from `go.monthly_usage`. The sample does not state the unit; the provider's docs call it dollars of usage per month. Regions, training and zero retention go to `privacy`.
6. `fill_gaps(offer, models_dev_entry)`: only fields that are None or empty, each noted in `sources` by dotted name. It returns also the list of disagreements (field, the provider's value, theirs). The provider's word always stays.
7. `offer_card.py`: `as_card(offer, card) -> dict` puts an offer together with a scorecard card (or none) in exactly the shape `catalog.make_model`, `gates.reasons` and `ranking.read_scores` read today. Identity and scores come from the card; limits, abilities and prices from the offer. Prices under a tier, batch or region that Heimdall never asks for are left out; those that depend on hour or prompt length must all arrive in `by_time` and `long_prompt`.
8. THE PROOF THAT OLD AND NEW AGREE: read OpenRouter's sample, make cards, build models with `catalog.make_model`, and compare with the models from today's `scorecard.json` for every id in both: window, answer limit, tools, efforts, prices. The scorecard was read on 2026-12-22, so real changes exist. Report how many agree fully and explain EVERY kind of difference: a changed fact at the provider, or a mistake in a reader. Fix the mistakes. Keep a small version of this comparison as a test.

Report for each source: entries, offers, skipped with reasons, how full each optional field is, and everything in `not_understood`.
You need no PostgreSQL and no speed test.

THE REVIEW FOUND:
1. 2,750 lines is far too much. `opencode.py` has 776, `vercel.py` 546, `models_dev.py` 481. Read all five readers together, find what they repeat, and move it to `_common.py` or make it a table. Aim for half the lines in total, without tricks and without losing a check. Delete anything that no saved reply needs.
2. There are no tests yet: `test_sources.py` and `test_offer_card.py`, as the brief asks.
3. The proof that old and new agree (point 8) is not done. It matters most.
4. DeepInfra and Requesty have no reader on purpose. Do not add one.

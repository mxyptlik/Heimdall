# New models appear by themselves

Agreed with the user on 2026-12-25. **Plan only: nothing here is built.** Start after the task 3 fixes.

## The aim

Heimdall finds new models, fills in their cards and keeps them current. People only tick or select. Nobody types a model name, edits a card, or updates or restarts Heimdall to get a new model.

## Today

- Provider lists are read every hour and stored as offers (`refresh.py`, `offer_store.py`).
- An offer is used only if it matches a card in `scorecard.json`. That file ships with the code and is made by hand with `lab/scorecard.py`, so a model released today cannot be used.
- `ranking.py` can already place a model that has no scores, from its family, or cautiously if it has no family.
- Some scores are copied by hand into `lab/published.json`.

## The plan

1. **Find.** When an hourly read brings an offer that matches no card, make a card for it instead of leaving it out.
2. **Fill in the facts.** Prices, limits, abilities, inputs and effort levels come from the provider's offer. Gaps may be filled from other trusted lists, such as models.dev, with the source recorded. A price or limit is never guessed: until both are known the model shows as "Details pending" and is not used.
3. **Judge how good it is.** First from its family, marked "Estimated". Real public scores replace the estimate when they arrive. With no family and no scores it can be ticked, but is ranked cautiously.
4. **Share the scores.** The project collects scores once a day and publishes one checked file, which every installation downloads. A missing, broken or suspicious file is refused and the last good one stays. Heimdall keeps working offline.
5. **Show it.** The model appears with a "New" label, with no restart.

## What people see

- **No limit on models:** Heimdall may use a new model by itself.
- **Their own list of models:** a new model appears unticked, because the list is a limit they set.
- **"Select all shown"** ticks everything a search or filter shows. It replaces ticking a whole company, because people choose models, never companies. The saved list holds only model ids.

## Care needed

- Providers may name one model differently. Unless it is certain that two names are the same model, keep them apart.
- Tests, batch versions, routers and models that do not answer in text stay out of automatic choice, as now.
- Only use score sources that can be read automatically and may be shared.

## Order of work

1. Find new models and fill in their facts.
2. Daily scores.
3. The screens: "New", "Estimated", "Details pending" and "Select all shown".

## Done when

Hide a real model's card, then "release" the model from a stand-in provider. Within one refresh it appears, has the right facts and an estimated place, can be ticked, and answers a request, with nobody touching anything. Also prove that a missing price keeps it unused, a broken score file changes nothing, real scores replace the estimate, and a person's own list does not grow by itself.

## Still to decide

- Where the daily score file is made and published.
- Which score sources may be shared.

THIS TASK is not in docs/speed-plan.md; read only that file's "Rules for every task", which hold here too. The design is `docs/model-schema.md` and the contract is `apps/api/src/heimdall_api/offer.py`: read both twice. You may NOT edit either. If real data does not fit the schema, do not bend the data and do not work around it: say so in the report with the example. That is one of the most useful things you can find.

Quality: small typed functions with one job each, no copy and paste between modules, no `Any` past the edge where JSON is read, no broad `except Exception`, no clever tricks. The reviewer will send back code that is long for no reason.

Saved real replies, downloaded today, in `/workspaces/Heimdall/.agents/samples/`: openrouter.json, opencode-go.json, zen.json, vercel.json, requesty.json, deepinfra.json, models-dev.json (four providers). You have no internet. Tests must not depend on that folder: put small real excerpts (3 to 6 entries each, chosen for their odd shapes) in the tests.

The first round ran out of time with 28 of its tests passing. What follows is its brief; the review's findings come after it.

YOUR TASK: keeping offers up to date. Files: new migration `migrations/0014_offers.sql` (another engineer owns 0013; the migration runner must accept a gap for now, check `db.py` or wherever they are applied and say what happens), new `src/heimdall_api/offer_store.py`, new `src/heimdall_api/refresh.py`, new `tests/test_refresh.py`. Do NOT edit `app.py`, `books.py` or `config.py`: other engineers are in them. Write in the report the exact lines to add there.

Another engineer is writing the readers in `src/heimdall_api/sources/` now. Agree on this and nothing more: a source is a frozen dataclass or protocol with `connection: str`, `url: str` and `read(reply: object, read_at: datetime) -> Reading`, where `Reading` has `offers: tuple[Offer, ...]` and `skipped: tuple[tuple[str, str], ...]`. Define the small protocol in `refresh.py` and use made-up sources in tests.

1. Tables: `core.offers` (connection, id, the offer as jsonb, a hash of its content, first_seen, last_seen, missed readings, gone_at), `core.offer_changes` (when, connection, id, what: new, changed, gone, back; for changed, the dotted names of the fields with old and new value), `core.offer_readings` (one row for each connection: last try, last success, last error in plain words, how many offers, next due). Look at earlier migrations for names, checks, grants and style.
2. The hash and the comparison leave out `read_at`, or everything would change every hour. Field order must not matter. frozensets are written sorted.
3. `Refresher.run_due()` reads each connection that is due. `Refresher.refresh(connection)` does it now, for a button. Two processes at the same moment read a list only once: claim the row with `FOR UPDATE SKIP LOCKED` or a lease that ends by itself after a crash, and never keep a transaction open during the download. A second button press within a minute gives the last result and does not ask the provider again.
4. Download: httpx, https only, no redirects to another host, 30 seconds, at most 32 MB counted while reading, JSON parsed with `parse_float=Decimal`. All of it is untrusted: a broken, huge or deeply nested reply is a failed reading with a plain error and changes no offer.
5. Rules: a model missing from two successful readings in a row is gone; seen again, it is back. A reading with fewer than half of the offers now present is refused as broken, unless the same is seen three times running, since providers do sometimes cut their list. A provider's first reading writes no "new" rows for each model, only the reading, or the log would start with hundreds of false news. Failures wait longer each time, up to six hours. A reading that succeeds is due again after the interval, plus or minus a tenth at random.
6. Writing is one transaction with few round trips (`unnest` or `jsonb_to_recordset`), not one statement for each model. Unchanged offers get only `last_seen`.
7. Reads for the app: all present offers of a connection, one offer, the latest changes newest first with a limit, and the state of each reading.
8. Tests on real PostgreSQL, with `httpx.MockTransport` and a clock you can set: new, changed (with exactly the changed fields named), gone after two, back, broken list refused, accepted on the third, failed download changes nothing, two refreshers at once make one request, a crash during a reading is taken over later, first reading silent, too large, redirect refused.

You need no speed test.

THE REVIEW FOUND:
1. `offer_store.py` has 691 lines and `tests/test_refresh.py` 1,212. Most of the test file is excerpts of real providers' lists, which belong to the readers' tests: remove them and use small made-up sources. In the store, look for SQL and conversions that are written more than once. Aim for half of both.
2. Check each of the brief's eight points against the code and the tests, one by one, and say for each where it is and which test proves it.
3. Run the two tests about simultaneous refreshers 30 times.

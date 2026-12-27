# Group b findings

Bugfix-3: TL-106, TL-107, TL-177 and TL-232 pass against the case text in docs/test-library.md; the entries below are history.

The assertions below fail on purpose. They have not been bent. Reproduce one with
`apps/api/.venv/bin/python system-tests/b/<file>.py <TL number>`.

## TL-232: a failed pinned choice stays in the conversation (`isolation.py`)

Setting `save`. A conversation turn picks model A. The workspace pins `openai/gpt-5`; the next turn
gets a 500 from the provider. The pin is removed. The following turn uses `openai/gpt-5`
(`same_conversation`), not A, and `core.sessions.committed_model` is `openai/gpt-5`.
Expected by the test library: the failed choice never becomes sticky. A 500 may count as possibly
billed, so this needs a decision on whether it is intended.

## TL-106: all of a key's models blocked (`keys.py`)

The workspace list has four models, the key two of them, and the workspace blocks those two.
`auto` with the key answers 400 `NO_SUITABLE_MODEL`; the test library expects 403
`KEY_HAS_NO_MODEL`. `narrowed()` in `preferences.py` does not look at blocked models.

## TL-107: a key's only connection is deleted (`keys.py`)

A key narrowed to provider `openai`; the only stored connection is then deleted. The call answers
503 `NO_SUITABLE_CONNECTION`; the test library expects 403 `KEY_HAS_NO_CONNECTION` when none is
left. Nothing is sent either way.

## TL-177: no skip reason for an excluded judge host (`judge.py`)

With the judge on and a connection policy `only: openai`, nothing is sent (correct), but
`core.judge_skips` stays empty: `Judge.offer` returns early without counting. The test library
expects the skip to be counted.

## Notes

- TL-173 (evidence report on a million rows, target under 2 s) took 5.0 s while another test suite
  was running and passed on a later run. Worth timing on an idle computer.
- TL-147: a bad `HEIMDALL_CAP_USD` or `HEIMDALL_PORT` names the group of settings, not the one
  setting. The test library allows that.

## TL-215: a streamed reply is `Cache-Control: no-cache`, not `no-store` (`leftover.py`)

The case expects `no-store` on every reply except `/v1/catalog`. A streamed chat reply sends
`no-cache` (set in `calls.py`), which allows a copy to be stored if it is checked before reuse.
Small: it is the answer to a POST with a key, which shared caches do not normally keep. Either send
`no-store` there or change the case's wording.

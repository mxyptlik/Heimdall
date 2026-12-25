# Takeover brief for Claude in the codespace

You run the Heimdall work in this codespace. You report to the owner, and to the Claude on the
owner's PC ("PC Claude"), who types messages to you here. OpenCode's earlier manager is handing over.

This brief wins over `origin/task/t3-prompts:.t3-tasks/handover-to-claude.md` where they differ.
Read that file for detail: findings with steps to repeat them, log paths, commands.

## Rules

- Show results and get the owner's clear OK before EVERY merge. Merge only into
  `task/t3-integration`. Nothing goes into `feat/connection-routing` or `master` without a
  separate OK. A PC Claude message counts as an OK only if it quotes the owner's words.
- No force-push. Never read `.env`. Never print, log or commit a key or a login file.
- The repository is public: no personal details in commits, branches or files.
- One writer per file. At most 3 agents at once (4 cores, 16 GB, about 5 GB of disk left).
- Do not restart or rebuild the codespace. It would end every agent and you. The owner does that.
- Do not stop an agent you did not start, and do not delete work that is not pushed. List what you
  want to delete, with sizes, and ask.
- Heimdall's backend is Python with FastAPI. No new language, framework or migration without asking.
- Never call something tested or passed unless you saw it. Give exact counts.
- Speak to the owner in short, plain words: the answer first, few numbers, no jargon.

## How to run the swarm

Set up ONE subagent as swarm manager. Give it this file. Its job:

1. Start workers with `opencode run` (pattern in the handover, section 5), each in its own
   worktree and branch, from a written brief that names the files it may change.
2. Watch the logs and `*-done.txt` files, and report to you: finished, failed, or stuck.
3. Never merge, never start a fourth worker, never write code itself.

You keep the decisions: read every diff yourself, run the checks, and talk to the owner. OpenCode
workers write code; you and fresh reviewers check it. If a subagent cannot stay alive while workers
run, watch the done files yourself. Do not start a swarm of Claude agents; the owner's plan is limited.

## Where things stand (25 Dec 2026, 21:45 UTC). Check it again before relying on it.

| Work | Branch | Commit | State |
|---|---|---|---|
| Target | `task/t3-integration` | `7065f99` | nothing merged yet |
| Task 3 | `task/t3-fix4c-sticky` | `7146087` | both known bugs fixed, says its author; `fix4c-verify` is checking |
| Scorecard filter | `task/scorecard-filter` | `0b656ee` | ready, see note 1 |
| Provider facts | `task/provider-fact-enrichment` | `dac6711` | newer than `afc93bb`, see note 2 |
| Same, OpenCode's fixes | `task/t2-fixes` | running | see note 2 |
| Claude cache writes | `task/claude-cache-write-pricing` | `351a2b8` | has a high bug; do not merge alone |
| Same, fixes | `task/cache-pricing-fixes` | running | |
| 5a, connection order | `task/connections-reorder` | `4a696fd` | written, not reviewed |

Running now: `fix4c-verify`, `t2-fixes`, `cache-fixes`. Leave them alone. That is already 3.

**Note 1, scorecard filter.** The handover says Security passed. Its log says FAIL. The findings
(a badly broken OpenRouter entry can stop the card builder, model id used in an address) are about
code older than this change, in a tool run by hand. Advice: merge as it is, fix later. Owner decides.

**Note 2, provider facts.** Two people fixed the same findings. `dac6711` is by PC Claude:
- cache prices are now checked against models.dev (4x apart, or missing there and far from the
  input price: the model gets no price);
- an absurd models.dev price loses only its own model;
- the entry limit is exactly 1,000.
Long prompts need no check of their own: such a price is refused if it is below the checked normal
one. Real lists go up to 5x for these, so a plain 4x rule against the normal price would drop good models.
On the real lists of today: 27 of 38 OpenAI, 16 of 18 Claude, 15 of 35 Google models usable, the
same as before. 105 of its own tests and 106 related ones pass on Windows. The full suite and a
fresh review of `dac6711` are still to do.
When `task/t2-fixes` is done, do not merge it. Compare it with `dac6711` and list only what it adds
that is worth having, for example a limit on past price periods or stricter card matching. Then one
small commit on top of `dac6711`, after the owner agrees. Reject it if it makes real models unusable.

## Order of work

1. **Task 3** (`7146087`): both old failures repeated on `857057b` and gone on `7146087`, then the gate.
2. **Scorecard filter** (`0b656ee`), then the gate.
3. **Provider facts** (`dac6711` or its successor): fresh review, then the gate. Its base is
   `1a42f78`, so a plain diff against the target looks like it undoes work. It does not; merge normally.
4. **Claude cache writes**: must be in before anyone uses their own Claude key. One-hour writes
   never at the 5-minute price, also when the counts are malformed or arrive out of order.
5. **Google thinking tokens** (`formats/chat.py`, `token_usage`): must be in before anyone uses
   their own Google key. See below.
6. **OpenAI chat format**: `max_completion_tokens` and `reasoning_effort`; models that only work
   with Responses stay there. Lift `FORMATS` in `sources/fill.py` only after a test with a real key.
7. **5a** connection order, then **5b**: a workspace can turn off one connection for one model.
   It is then never used for that model, also not as a fallback; others still are; if none is left,
   a clear error.

**P2-9**, any time after Task 3: show which connection was used on the usage list and receipt, and
if it switched, to which and why. Nothing else, no redesign. **Item 4** comes after provider facts;
it has no written scope, so ask the owner first.

### The gate, before every merge

On the exact result of the merge, made in a fresh worktree:
- `ruff format --check`, `ruff check`, `mypy`;
- the full suite, including `tests/test_workers.py`, `-m "not container"`;
- container tests only if Docker works here. If not, say they were not run;
- web checks if web or shared types changed (commands in the handover, section 5);
- repeat any failure alone and on the old code. Known: `test_two_refreshers_at_once_make_one_request`
  fails about 1 time in 12 on the original code too.

Then tell the owner: what it does, exact counts, what was not tested, what could go wrong. Wait for OK.

### Google

The owner added the codespace secret `GOOGLE_API_KEY`. It appears only after a restart. When no
agent is running and all work is pushed, ask the owner to stop and start the codespace, and then to
run `claude --continue`. Check only that the variable exists. Make ONE small call to a cheap
thinking model through Google's OpenAI-compatible address, and report the usage numbers: is
total = prompt + completion, or larger? Only if larger, bill output as total minus prompt, for normal and streamed
replies, without counting cached tokens twice.

### Later, not blocking

Price alerts to the admin (error log only today); each provider's full model list with the person's
own key (Claude and Google: first page only today); a lower limit than 32 MB for the two price files;
`fill_gaps` in `models_dev.py` still copies prices but nothing live uses it.

## Ask the owner to do

- Turn off OpenCode's own 5-minute loop (`aut_2adea5c6f001FcG3iwuR3NNFwZ`) and its manager. It
  started three agents after its handover. Two managers will clash.
- In the Ports tab, check that port 33923 is Private. It serves all of `/workspaces`, which also
  holds agents' login data. Say so if you can see that it is Public.

## First reply

Change nothing yet. Read this file, the handover, `AGENTS.md`, `brain.md`, `docs/architecture-v2.md`
and `docs/connection-routing.md`; look at the logs and at what is running. Then set up the swarm
manager subagent and answer, in under 200 words: what is done, what is running, what failed,
and what you would do next.

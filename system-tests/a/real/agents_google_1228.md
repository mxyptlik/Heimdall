# google agent runs, 2026-12-28 UTC

Each agent ran in a disposable home after a dry run. A pass requires a changed calc.py and the agent running the unchanged test successfully. Reply excerpts retain only selected tool and task words.

## claude — works

- HTTP 200
- HTTP 200 tool_calls calc.py Read
- HTTP 200 tool_calls return a + b calc.py Edit
- HTTP 200 tool_calls python3 test_calc.py Bash

## codex — works

- HTTP 200
- HTTP 200 tool_calls calc.py exec_command
- HTTP 200 tool_calls calc.py return a + b python3 test_calc.py exec_command

## opencode — first run before c4cfee9

- HTTP 200 model list
- HTTP 200 calc.py
- HTTP 200 tool_calls calc.py read
- HTTP 400 Function call is missing a thought_signature

## opencode — works

- HTTP 200
- HTTP 200 calc.py
- HTTP 200 tool_calls calc.py read
- HTTP 200 tool_calls calc.py return a + b edit
- HTTP 200 tool_calls python3 test_calc.py bash

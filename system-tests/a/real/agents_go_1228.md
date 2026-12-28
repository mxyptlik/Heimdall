# go agent runs, 2026-12-28 UTC

Each agent ran in a disposable home after a dry run. A pass requires a changed calc.py and the agent running the unchanged test successfully. Reply excerpts retain only selected tool and task words.

## claude — works

- HTTP 200 read calc.py tool_calls Read
- HTTP 200 Edit calc.py edit tool_calls return a + b read
- HTTP 200 tool_calls Bash python3 test_calc.py read

## codex — works

- HTTP 200 read calc.py tool_calls exec_command
- HTTP 200 edit apply_patch calc.py read exec_command tool_calls
- HTTP 200 tool_calls exec_command python3 test_calc.py read

## opencode — works

- HTTP 200 read calc.py tool_calls
- HTTP 200 tool_calls edit calc.py return a + b read
- HTTP 200 tool_calls bash python3 test_calc.py read

# openrouter agent runs, 2026-12-28 UTC

Each agent ran in a disposable home after a dry run. A pass requires a changed calc.py and the agent running the unchanged test successfully. Reply excerpts retain only selected tool and task words.

## claude — works

- HTTP 200 read Read calc.py
- HTTP 200 read calc.py Edit return a + b
- HTTP 200 read calc.py Bash python3 test_calc.py

## codex — works

- HTTP 200 exec_command read tool_calls Read calc.py python3 test_calc.py
- HTTP 200 exec_command read tool_calls calc.py
- HTTP 200 exec_command read tool_calls apply_patch calc.py return a + b
- HTTP 200 exec_command read tool_calls apply_patch return a + b calc.py
- HTTP 200 exec_command read tool_calls calc.py python3 test_calc.py

## opencode — works

- HTTP 200 Read calc.py read tool_calls
- HTTP 200 read tool_calls edit calc.py return a + b
- HTTP 200 calc.py tool_calls bash python3 test_calc.py

Finish Task D, "use every processor core" (`__main__.py`, `config.py`, `app.py`, `README.md`, `.env.example`, `tests/test_workers.py`). The review found:

1. `tests/test_workers.py::test_two_workers_never_pass_the_cap` never finished on a slow computer. Find out whether it was only slow or whether something hangs, such as a worker that does not stop or a request without an answer. Put a time limit on every wait in the test, so that it fails with a clear message and never hangs. No process may be left behind, also when it fails.
2. `_configuration_error` sends SIGTERM to the parent process from a worker. On Windows `os.kill` ends the parent at once, and in a container the parent may be something else. `main` already checks the settings before it starts any worker, so this path is almost unreachable. Remove it unless you can show a case that needs it: a worker that cannot read its settings may simply exit with one line.
3. `_without_query` is imported into `__main__` and listed in `__all__` only for a test. Move it and `configure_logging` to `logs.py` if that fits what is there, or else to a small new module, and import it from there in the test.
4. With one worker nothing may change. With several, stopping must let running streams finish, as it does now with one: test it.
5. Report what each process keeps in its own memory (`live.py`, `routing.py`, `signs.py`, `reader.py`, `calls.py`) and what that means with several processes. Do not change those files.
6. Measure requests a second with 1, 2 and 4 workers on this computer, using the scenario "small-16-eight-teams" of `tests/speed.py`, in a temporary script that you do not keep. Give the numbers as they are.
7. Must pass: test_workers, test_step1, test_step4, test_units, test_signin if it exists.

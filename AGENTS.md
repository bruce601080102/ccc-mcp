# Repository workflow policy

- GitHub Actions must never start automatically after a push, pull request, tag, or schedule. `Release` is started by the user with `workflow_dispatch` only. `Package checks` may also be started by the user with `workflow_dispatch`, to see the test results without releasing; `Release` calls it with `workflow_call`.
- Do not add automatic GitHub Actions triggers unless the user explicitly changes this policy.
- The user chooses the release version in the manual GitHub Release form. Do not choose or bump a release version on the user's behalf.

# Testing policy

- After a large change, run the whole suite (`python -m pytest -n 3`) and see it pass before saying the work is done. When only related tests were run, say so. Do not run it while the user's own tasks are working.
- Tests must not depend on the computer they run on. `tests/clean_machine.py` gives every run an empty user folder, no `codex` or `claude`, and UTC; a test that needs a tool brings its own stand-in. Do not work around it.
- What differs between operating systems and Python versions only shows in CI. Before a release, ask the user to run `Package checks` by hand on GitHub.

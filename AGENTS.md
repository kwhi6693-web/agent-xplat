# agent-xplat

Check: `python -m pip install -e ".[dev]"`, then `python -m pytest -q` and `python -m agent_xplat scan .`.
Repository rules (no network, never run target code, deterministic output, no local paths or secrets, every rule tested) are enforced by `tests/test_repo_invariants.py`; read the failing test, not prose.

Judgment calls the tests cannot make:

- When unsure whether a pattern is a real portability break, keep it a low-confidence suggestion, never a blocker; an autofix that cannot prove behavior is unchanged stays a suggestion.
- Report a runtime check as passed only from real command output on that environment; unavailable means UNVERIFIED, not PASS.

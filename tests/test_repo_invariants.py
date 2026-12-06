"""Mechanical checks for rules that used to live only as prose.

Each test replaces a sentence from AGENTS.md, docs/PROJECT_RULES.md,
docs/PROJECT_DEFINITION_OF_DONE.md or CONTRIBUTING.md. If one fails, the
message says which rule was broken.
"""

from __future__ import annotations

import ast
import hashlib
import json
import re
import shutil
import subprocess
from pathlib import Path

from agent_xplat import __version__
from agent_xplat.cli import main
from agent_xplat.rules.registry import all_rules

ROOT = Path(__file__).parents[1]
SRC = ROOT / "src" / "agent_xplat"

NETWORK_MODULES = {"socket", "ssl", "urllib", "http", "ftplib", "smtplib", "requests", "httpx", "aiohttp", "telnetlib"}
DYNAMIC_CODE_MODULES = {"importlib", "runpy", "code", "codeop"}
# Only these modules may start processes: git provenance/diff, and the
# explicit allowlisted runtime verifier (`agent-xplat test`).
SUBPROCESS_ALLOWED = {"diff.py", "provenance.py", "verification.py"}
# Debt ratchet: rules registered without any test that names their ID.
# Remove an entry when you add its positive + negative test; never add one.
UNTESTED_RULES_DEBT = {
    "AX-QUOTE-001", "AX-QUOTE-003", "AX-QUOTE-006",
    "AX-FS-003", "AX-FS-004", "AX-FS-005", "AX-FS-006",
    "AX-NODE-003",
}


def _src_modules():
    for path in sorted(SRC.rglob("*.py")):
        yield path, ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def _imported_roots(tree: ast.AST) -> set[str]:
    roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            roots.add(node.module.split(".")[0])
    return roots


def test_no_network_imports_in_package():
    """PROJECT_RULES 9 / AGENTS scope: no network, telemetry or upload path."""
    offenders = {
        str(path.relative_to(ROOT)): sorted(_imported_roots(tree) & NETWORK_MODULES)
        for path, tree in _src_modules()
        if _imported_roots(tree) & NETWORK_MODULES
    }
    assert not offenders, f"network modules imported: {offenders}"


def test_package_never_imports_or_execs_target_code():
    """PROJECT_RULES 1 and 7: the scanner parses but never imports or runs target code."""
    offenders: list[str] = []
    for path, tree in _src_modules():
        rel = str(path.relative_to(ROOT))
        for name in sorted(_imported_roots(tree) & DYNAMIC_CODE_MODULES):
            offenders.append(f"{rel}: imports {name}")
        if "subprocess" in _imported_roots(tree) and path.name not in SUBPROCESS_ALLOWED:
            offenders.append(f"{rel}: imports subprocess outside {sorted(SUBPROCESS_ALLOWED)}")
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in {"exec", "eval", "compile", "__import__"}:
                offenders.append(f"{rel}:{node.lineno}: calls {node.func.id}()")
    assert not offenders, "\n".join(offenders)


def _tree_digest(root: Path) -> dict[str, str]:
    return {
        str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def test_scan_is_read_only_and_does_not_run_target_code(tmp_path: Path, capsys):
    """PROJECT_RULES 1: scan is read-only and never executes the repository it scans."""
    target = tmp_path / "target"
    shutil.copytree(ROOT / "tests" / "fixtures" / "mixed", target)
    sentinel = tmp_path / "EXECUTED"
    (target / "conftest.py").write_text(f"open({str(sentinel)!r}, 'w').close()\n", encoding="utf-8")
    (target / "setup.py").write_text(f"open({str(sentinel)!r}, 'w').close()\n", encoding="utf-8")
    (target / "run.sh").write_text(f"#!/bin/sh\ntouch {sentinel}\n", encoding="utf-8")
    before = _tree_digest(target)
    main(["scan", str(target), "--format", "json", "--no-baseline"])
    capsys.readouterr()
    assert not sentinel.exists(), "scan executed target code"
    assert _tree_digest(target) == before, "scan modified the target tree"


def test_scan_json_is_identical_across_runs_except_timestamp(tmp_path: Path, capsys):
    """PROJECT_RULES 5: order, fingerprints, scores and keys are stable."""
    outputs = []
    for _ in range(2):
        main(["scan", str(ROOT / "tests" / "fixtures" / "mixed"), "--format", "json", "--no-baseline"])
        outputs.append(capsys.readouterr().out)
    first, second = (json.loads(out) for out in outputs)
    # scan_timestamp is the only field allowed to vary between runs.
    first.pop("scan_timestamp")
    second.pop("scan_timestamp")
    assert json.dumps(first) == json.dumps(second)  # also compares key order


def _tracked_files(*pathspecs: str) -> list[Path]:
    try:
        listed = subprocess.run(
            ["git", "ls-files", "-z", "--", *pathspecs], cwd=ROOT, capture_output=True, check=True
        ).stdout.decode().split("\0")
    except (OSError, subprocess.CalledProcessError):  # sdist without .git
        return []
    return [ROOT / name for name in listed if name]


MACHINE_PATH = re.compile(r"/home/[a-z][\w.-]*/|/Users/[A-Za-z][\w.-]*/|[A-Za-z]:\\Users\\")
SECRET = re.compile(r"ghp_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,}|AKIA[0-9A-Z]{16}|sk-[A-Za-z0-9]{32,}|-----BEGIN [A-Z ]*PRIVATE KEY")


def test_no_machine_paths_or_secrets_outside_fixtures():
    """AGENTS scope / DoD: no absolute local paths, credentials or tokens in the repo.

    tests/fixtures is excluded on purpose: it holds deliberate absolute-path inputs.
    """
    offenders = []
    for path in _tracked_files(".", ":!tests/fixtures", ":!tests/snapshots", ":!docs/assets", ":!tests/test_repo_invariants.py"):
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, FileNotFoundError):
            continue
        for lineno, line in enumerate(text.splitlines(), 1):
            if MACHINE_PATH.search(line) or SECRET.search(line):
                offenders.append(f"{path.relative_to(ROOT)}:{lineno}: {line.strip()[:80]}")
    assert not offenders, "\n".join(offenders)


def test_every_rule_is_named_by_a_test():
    """CONTRIBUTING: each rule has a test asserting its exact rule ID (ratcheted)."""
    corpus = "".join(
        p.read_text(encoding="utf-8", errors="ignore")
        for p in (ROOT / "tests").rglob("*")
        if p.is_file() and p.suffix in {".py", ".json", ".txt"} and p.name != "test_repo_invariants.py"
    )
    ids = {rule.rule_id for rule in all_rules()}
    untested = {rule_id for rule_id in ids if rule_id not in corpus}
    assert untested <= UNTESTED_RULES_DEBT, f"new rule(s) without a test naming them: {sorted(untested - UNTESTED_RULES_DEBT)}"
    # Paying debt is never an error: naming a listed rule in a new test must not fail CI
    # (an earlier version did, and agents learned to avoid naming rule IDs). Prune the list by hand.


def test_python_is_parsed_only_through_parse_python():
    """Rules reuse parsers.parse_python (one place handles SyntaxError and filenames)."""
    offenders = []
    for path, tree in _src_modules():
        if path.name == "parsers.py":
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "parse" \
                    and isinstance(node.func.value, ast.Name) and node.func.value.id in {"ast", "python_ast"}:
                offenders.append(f"{path.relative_to(ROOT)}:{node.lineno}")
    assert not offenders, f"call parsers.parse_python instead of ast.parse: {offenders}"


def test_changelog_has_an_entry_for_the_package_version():
    """Release discipline: the version in the package is documented."""
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert f"## [{__version__}]" in text


def test_agent_instructions_commands_are_the_ones_ci_runs():
    """AGENTS.md may list commands only if CI actually runs them, so it cannot go stale."""
    agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    workflow = (ROOT / ".github" / "workflows" / "agent-xplat.yml").read_text(encoding="utf-8")
    commands = re.findall(r"`(python -m [^`]+)`", agents)
    assert commands, "AGENTS.md should list the check commands"
    for command in commands:
        assert command.split(" -q")[0] in workflow, f"AGENTS.md command not run in CI: {command}"
    assert len(agents.encode("utf-8")) <= 1200, "AGENTS.md is a budget: move rules into tests instead of prose"

"""Single-line `- run: ...` steps are shell text, scoped like `run: |` blocks.

Three of nine independent runs in the instruction ablation found this gap.
"""
from pathlib import Path

from agent_xplat.config import Config
from agent_xplat.discovery import source_file_from_path
from agent_xplat.rules import analyze_source

HEAD = "name: ci\non: [push]\njobs:\n  b:\n    runs-on: {runner}\n    steps:\n"


def _scan(tmp_path: Path, runner: str, steps: str):
    workflow = tmp_path / ".github" / "workflows" / "ci.yml"
    workflow.parent.mkdir(parents=True, exist_ok=True)
    workflow.write_text(HEAD.format(runner=runner) + steps, encoding="utf-8")
    return analyze_source(source_file_from_path(workflow, tmp_path), Config())


def test_single_line_run_step_is_scanned_on_windows(tmp_path: Path):
    findings = _scan(tmp_path, "windows-latest", "      - run: FOO=bar echo hi\n")
    matches = [f for f in findings if f.rule_id == "AX-SHELL-003"]
    assert matches and matches[0].location.line == 7
    assert matches[0].location.column == len("      - run: ") + 1
    assert "windows-powershell" in matches[0].affected_targets
    assert matches[0].code == "- run: FOO=bar echo hi"


def test_single_line_run_step_in_step_attributes_is_scanned(tmp_path: Path):
    findings = _scan(tmp_path, "windows-latest", "      - name: x\n        run: FOO=bar echo hi\n")
    assert any(f.rule_id == "AX-SHELL-003" and f.location.line == 8 for f in findings)


def test_single_line_bash_step_on_linux_keeps_executor_scoping(tmp_path: Path):
    findings = _scan(tmp_path, "ubuntu-latest", "      - shell: bash\n        run: FOO=bar echo hi\n")
    assert not [f for f in findings if f.rule_id == "AX-SHELL-003"]


def test_block_scalar_and_non_run_keys_are_unchanged(tmp_path: Path):
    findings = _scan(tmp_path, "windows-latest", "      - name: FOO=bar echo hi\n        run: |\n          echo ok\n")
    assert not [f for f in findings if f.rule_id == "AX-SHELL-003"]


def test_shell_of_previous_step_does_not_leak_into_next_step(tmp_path: Path):
    """Found while fixing the above: step 2 runs in PowerShell on Windows, not step 1's bash."""
    steps = (
        "      - name: a\n        shell: bash\n        run: |\n          echo a\n"
        "      - name: b\n        run: |\n          FOO=bar echo hi\n"
    )
    findings = _scan(tmp_path, "windows-latest", steps)
    matches = [f for f in findings if f.rule_id == "AX-SHELL-003"]
    assert matches and "windows-powershell" in matches[0].affected_targets


def test_shell_declared_after_inline_run_still_scopes(tmp_path: Path):
    findings = _scan(tmp_path, "ubuntu-latest", "      - run: FOO=bar echo hi\n        shell: bash\n")
    assert not [f for f in findings if f.rule_id == "AX-SHELL-003"]

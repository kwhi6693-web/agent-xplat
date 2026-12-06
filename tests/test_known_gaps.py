"""Known detector gaps found independently by several agents during the instruction ablation.

strict=True: when a gap is fixed the test starts passing and CI fails until the xfail is removed.
"""
from pathlib import Path

import pytest

from agent_xplat.config import Config
from agent_xplat.discovery import source_file_from_path
from agent_xplat.rules import analyze_source


@pytest.mark.xfail(strict=True, reason="single-line `- run: ...` steps are not treated as shell text")
def test_single_line_workflow_run_step_is_scanned(tmp_path: Path):
    workflow = tmp_path / ".github" / "workflows" / "ci.yml"
    workflow.parent.mkdir(parents=True)
    workflow.write_text(
        "name: ci\non: [push]\njobs:\n  b:\n    runs-on: windows-latest\n    steps:\n      - run: FOO=bar echo hi\n",
        encoding="utf-8",
    )
    findings = analyze_source(source_file_from_path(workflow, tmp_path), Config())
    assert any(f.rule_id == "AX-SHELL-003" and f.location.line == 7 for f in findings)

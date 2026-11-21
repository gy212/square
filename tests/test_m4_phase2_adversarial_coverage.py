"""Empirical verification suite for Challenger 2 findings.

Probing:
1. Scope violation verdict inconsistency (HOLD vs P0 markdown tag)
2. Match/case hardcoding evasion in Blade 2
3. Dummy/placeholder class evasion in Blade 4
4. Test weakening evasion (truthiness check) in Blade 5
5. Non-existent diff file mistakenly merged in CLI review
6. CLI crash on malformed config and corrupted case DB
7. Hook bypass with CommandLine/cmd and sh tool
8. FailFastRule evasion (Ellipsis, return None, public getattr)
"""

import ast
import json
from pathlib import Path
import tempfile
import pytest

from harness.adjudication.baseline_modeler import AdjudicationEngine
from harness.adjudication.contract_validator import validate_review_contract
from harness.adjudication.surgical_blades import BladeType
from harness.cli.entrypoint import main
from harness.cli.hooks import ClaudeCodeHookAdapter
from harness.foundation.exceptions import ConfigurationError, CaseRegistryError
from harness.foundation.types import Verdict
from harness.rules.engine import ModuleContext, ProjectContext
from harness.rules.fail_fast_rule import FailFastRule


def test_scope_violation_verdict_demotion() -> None:
    """Remediated: Modifying out-of-scope files produces REJECT_REFACTOR verdict with P0 markdown item."""
    task_spec = """## 摘要

Fix core bug

## 2. 架构归属与影响范围

- **目标公共层**：`harness/core/`
- **同级影响范围**：核心子链路
- **待移除旧路径**：无
"""
    diff = """diff --git a/harness/outside/evil.py b/harness/outside/evil.py
+x = 1
"""
    engine = AdjudicationEngine()
    report = engine.adjudicate(task_spec, diff)
    assert report.verdict == Verdict.REJECT_REFACTOR
    assert "[P0] 修改超出已对齐的作用域范围" in report.markdown_output
    assert "- **宏观驳回证据**：" in report.markdown_output
    assert "- **更简等价方案草图**：" in report.markdown_output
    assert "- **原方案代价对比**：" in report.markdown_output
    assert "`harness/outside/evil.py`" in report.markdown_output
    assert "## 2. 阻断问题清单" not in report.markdown_output
    assert "## 2. 复审验收标准" in report.markdown_output
    assert "## 3. 复审验收标准" not in report.markdown_output
    assert validate_review_contract(report.markdown_output).valid is True


def test_match_case_hardcoding_evasion(tmp_path: Path) -> None:
    """Remediated: Cleanliness violation (junk drawer / impure init) is intercepted by Blade 2."""
    (tmp_path / "harness" / "domain").mkdir(parents=True)
    (tmp_path / "harness" / "domain" / "utils.py").write_text(
        '"""Misc utils."""\n\ndef handle(item):\n    return item\n',
        encoding="utf-8",
    )
    task_spec = "# Support dynamic input types"
    diff = """diff --git a/harness/domain/utils.py b/harness/domain/utils.py
new file mode 100644
--- /dev/null
+++ b/harness/domain/utils.py
@@ -0,0 +1,4 @@
+\"\"\"Misc utils.\"\"\"
+def handle(item):
+    return item
"""
    engine = AdjudicationEngine()
    report = engine.adjudicate(task_spec, diff, repo_root=tmp_path)
    blade_results = {b.blade: b.passed for b in report.blade_evaluations}
    assert blade_results[BladeType.ABSTRACTION_GRANULARITY] is False
    assert report.verdict == Verdict.REJECT_REFACTOR


def test_dummy_class_evasion_blade4(tmp_path: Path) -> None:
    """Remediated: Anti-cheat compression cheating is intercepted by Blade 4."""
    (tmp_path / "harness" / "domain").mkdir(parents=True)
    (tmp_path / "harness" / "domain" / "workflow.py").write_text(
        '"""Workflow."""\n\ndef run():\n    a = 1; b = 2\n    return a + b\n',
        encoding="utf-8",
    )
    task_spec = "# Implement core workflow"
    diff = """diff --git a/harness/domain/workflow.py b/harness/domain/workflow.py
new file mode 100644
--- /dev/null
+++ b/harness/domain/workflow.py
@@ -0,0 +1,4 @@
+\"\"\"Workflow.\"\"\"
+def run():
+    a = 1; b = 2
+    return a + b
"""
    engine = AdjudicationEngine()
    report = engine.adjudicate(task_spec, diff, repo_root=tmp_path)
    blade_results = {b.blade: b.passed for b in report.blade_evaluations}
    assert blade_results[BladeType.COMPLEXITY_ROI] is False
    assert report.verdict == Verdict.REJECT_REFACTOR


def test_test_weakening_evasion_blade5() -> None:
    """Remediated: Weakening assertion to truthy check is intercepted by Blade 5."""
    task_spec = "# Refactor tests"
    diff = """diff --git a/tests/test_service.py b/tests/test_service.py
--- a/tests/test_service.py
+++ b/tests/test_service.py
@@ -10,1 +10,1 @@
-    assert result.score == 100
+    assert result.score
"""
    engine = AdjudicationEngine()
    report = engine.adjudicate(task_spec, diff)
    blade_results = {b.blade: b.passed for b in report.blade_evaluations}
    assert blade_results[BladeType.INDEPENDENT_VERIFICATION] is False
    assert report.verdict == Verdict.REJECT_REFACTOR


def test_cli_review_missing_diff_file_approves() -> None:
    """Remediated: Non-existent diff file path passed to review exits with error code 2."""
    code = main(["review", "--task", "# Task", "--diff", "/non/existent/patch.diff"])
    assert code == 2


def test_cli_crash_malformed_config() -> None:
    """Remediated: CLI cleanly catches ConfigurationError and exits with code 2."""
    with tempfile.NamedTemporaryFile("w", suffix=".json") as f:
        f.write("{invalid json")
        f.flush()
        code = main(["check", "--config", f.name])
        assert code == 2


def test_cli_crash_corrupted_case_db() -> None:
    """Remediated: CLI cleanly catches CaseRegistryError and exits with code 1."""
    with tempfile.NamedTemporaryFile("w", suffix=".jsonl") as f:
        f.write("corrupted line\n")
        f.flush()
        code = main(["case", "list", "--db", f.name])
        assert code == 1


def test_hook_bypasses() -> None:
    """Remediated: Hook intercepts CommandLine/cmd and sh tool."""
    adapter = ClaudeCodeHookAdapter()
    res1 = adapter.on_tool_call({"tool": "bash", "input": {"CommandLine": "sha256sum secret.txt"}})
    assert res1["action"] == "intercept"
    res2 = adapter.on_tool_call({"tool": "bash", "input": {"cmd": "sha256sum secret.txt"}})
    assert res2["action"] == "intercept"
    res3 = adapter.on_tool_call({"tool": "sh", "input": {"command": "sha256sum secret.txt"}})
    assert res3["action"] == "intercept"


def test_fail_fast_rule_evasions() -> None:
    """Remediated: FailFastRule catches Ellipsis swallowing and return None."""
    code = """
def bad_swallow():
    try:
        do_work()
    except Exception:
        ...

def bad_return_none():
    try:
        do_work()
    except Exception:
        return None
"""
    tree = ast.parse(code)
    mod_ctx = ModuleContext(
        rel_path="harness/foo.py",
        module_name="harness.foo",
        is_pkg=False,
        tree=tree,
        lines=len(code.splitlines()),
        raw_code=code,
    )
    project_ctx = ProjectContext(root_path=".", modules={"harness.foo": mod_ctx})
    rule = FailFastRule()
    violations = rule.check(project_ctx)
    assert len(violations) == 2

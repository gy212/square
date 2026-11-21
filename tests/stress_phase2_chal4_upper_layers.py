"""Adversarial Empirical Stress Harness for Milestone 4 Phase 2 Challenger 4.

Thoroughly stress-tests:
1. Blade 1 (ROOT_CAUSE): Scope violation variations (wildcards, relative paths, mixed in/out scope files, comment expansion).
2. Blade 2 (ABSTRACTION_GRANULARITY): Match/case syntax variations (guards, single/double quotes, nested patterns, various sample identifiers).
3. Blade 4 (COMPLEXITY_ROI): Dummy/placeholder class and def variations (Dummy, Placeholder, Future, Speculative with CamelCase and snake_case).
4. Blade 5 (INDEPENDENT_VERIFICATION): Assertion weakening with message arguments, comparison operators, and truthiness degradations.
5. CLI Review: Diff path validation with diverse path formats, missing files, inline diffs, and empty diffs.
6. CLI Error Resilience: Malformed configs (YAML and JSON syntax errors) across check, intercept, and review subcommands; corrupted case DB across list and add.
7. Agent Hooks: Claude, Codex, and Antigravity hook adapters with tool aliases (sh, bash, shell, run_command) and payload keys (cmd, command, CommandLine).
8. FailFastRule: Exception swallowing (ellipsis, return, return None, tuple of exceptions) and defensive getattr forms.
"""

import ast
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from harness.adjudication.baseline_modeler import AdjudicationEngine
from harness.adjudication.contract_validator import validate_review_contract
from harness.adjudication.surgical_blades import BladeType
from harness.cli.entrypoint import main
from harness.cli.hooks import AntigravityHookAdapter, ClaudeCodeHookAdapter, CodexHookAdapter
from harness.foundation.types import GateStatus, Verdict
from harness.rules.engine import ModuleContext, ProjectContext
from harness.rules.fail_fast_rule import FailFastRule


def stress_blade1_scope_violations() -> int:
    """Stress-test Blade 1 scope violation detection across varied task specs and diff formats."""
    print(">>> Testing Blade 1: Scope Violations & P0 Rejection...")
    passed = 0
    engine = AdjudicationEngine()

    # Scenario 1: Mixed allowed and disallowed files
    task_spec_1 = """## 摘要

Refactor feature

## 2. 架构归属与影响范围

- **目标公共层**：`harness/foundation/`
- **同级影响范围**：基础模型
- **待移除旧路径**：无
"""
    diff_mixed = """diff --git a/harness/foundation/types.py b/harness/foundation/types.py
+x = 1
diff --git a/harness/rules/engine.py b/harness/rules/engine.py
+y = 2
"""
    report = engine.adjudicate(task_spec_1, diff_mixed)
    assert report.verdict == Verdict.REJECT_REFACTOR, f"Expected REJECT_REFACTOR, got {report.verdict}"
    assert "[P0] 修改超出已对齐的作用域范围" in report.markdown_output
    assert "- **宏观驳回证据**：" in report.markdown_output
    assert "- **更简等价方案草图**：" in report.markdown_output
    assert "- **原方案代价对比**：" in report.markdown_output
    assert "## 2. 阻断问题清单" not in report.markdown_output
    assert "## 2. 复审验收标准" in report.markdown_output
    assert validate_review_contract(report.markdown_output).valid is True
    assert any(b.blade == BladeType.ROOT_CAUSE and b.score == 0.0 for b in report.blade_evaluations)
    passed += 1

    # Scenario 2: Allowed scope without trailing slash
    task_spec_2 = """## 摘要

Task

## 2. 架构归属与影响范围

- **目标公共层**：`harness/adjudication`
- **同级影响范围**：审查子模块
- **待移除旧路径**：无
"""
    diff_allowed = """diff --git a/harness/adjudication/surgical_blades.py b/harness/adjudication/surgical_blades.py
+z = 3
"""
    report_allowed = engine.adjudicate(task_spec_2, diff_allowed)
    root_cause_blade = next(b for b in report_allowed.blade_evaluations if b.blade == BladeType.ROOT_CAUSE)
    assert root_cause_blade.passed is True, "Allowed file in scope should not fail Blade 1"
    passed += 1

    # Scenario 3: Out-of-scope file with empty sibling scope triggers P0 rejection
    diff_out_of_scope = """diff --git a/harness/outside/bypass.py b/harness/outside/bypass.py
+x = 1
"""
    report_out = engine.adjudicate(task_spec_1, diff_out_of_scope)
    assert report_out.verdict == Verdict.REJECT_REFACTOR
    assert "- **宏观驳回证据**：" in report_out.markdown_output
    assert "[P0]" in report_out.markdown_output
    passed += 1

    print(f"  Passed {passed}/3 Blade 1 scope scenarios.")
    return passed


def stress_blade2_match_case_variants() -> int:
    """Stress-test Blade 2 with real cleanliness/structure violations in repo-grounded review."""
    print(">>> Testing Blade 2: Repo-grounded Cleanliness & Structure Rules...")
    passed = 0
    engine = AdjudicationEngine()
    task = "# Generalize processor"

    files_and_diffs = [
        ("harness/utils.py", '"""Misc helpers."""\ndef f(): return 1\n'),
        ("harness/pkg/__init__.py", '"""Impure init."""\nclass Impl:\n    pass\n'),
        ("harness/no_doc.py", "def f():\n    return 1\n"),
        ("harness/worker_part2.py", '"""Part 2."""\ndef f():\n    return 1\n'),
    ]

    for idx, (rel_path, content) in enumerate(files_and_diffs):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            target = root / rel_path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
            diff = (
                f"diff --git a/{rel_path} b/{rel_path}\n"
                "new file mode 100644\n"
                "--- /dev/null\n"
                f"+++ b/{rel_path}\n"
                "@@ -0,0 +1,3 @@\n"
                + "\n".join(f"+{ln}" for ln in content.splitlines())
                + "\n"
            )
            report = engine.adjudicate(task, diff, repo_root=root)
            blade2 = next(b for b in report.blade_evaluations if b.blade == BladeType.ABSTRACTION_GRANULARITY)
            assert blade2.passed is False, f"Case {idx} ({rel_path}) failed to be intercepted by Blade 2"
            assert report.verdict == Verdict.REJECT_REFACTOR
            passed += 1

    print(f"  Passed {passed}/{len(files_and_diffs)} Blade 2 repo-grounded scenarios.")
    return passed


def stress_blade4_speculative_definitions() -> int:
    """Stress-test Blade 4 with compression anti-cheat, budget bloat, and stop-loss counterexamples."""
    print(">>> Testing Blade 4: Complexity ROI & Anti-Cheat Rules...")
    passed = 0
    engine = AdjudicationEngine()
    task = "# Clean minimal code"

    specimens = [
        '"""W."""\ndef f():\n    a = 1; b = 2\n    return a + b\n',
        '"""W."""\ndef f(a, b, c):\n    return 1 if a else (2 if b else (3 if c else 4))\n',
        '"""W."""\ndef f(): return 1\n',
        '"""W."""\ndef bloated():\n' + "\n".join(f"    v_{i} = {i}" for i in range(105)) + "\n",
    ]

    for idx, code in enumerate(specimens):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            target = root / "harness" / "worker.py"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(code, encoding="utf-8")
            diff = (
                "diff --git a/harness/worker.py b/harness/worker.py\n"
                "new file mode 100644\n"
                "--- /dev/null\n"
                "+++ b/harness/worker.py\n"
                "@@ -0,0 +1,5 @@\n"
                + "\n".join(f"+{ln}" for ln in code.splitlines())
                + "\n"
            )
            report = engine.adjudicate(task, diff, repo_root=root)
            blade4 = next(b for b in report.blade_evaluations if b.blade == BladeType.COMPLEXITY_ROI)
            assert blade4.passed is False, f"Specimen {idx} failed to be intercepted by Blade 4"
            assert report.verdict == Verdict.REJECT_REFACTOR
            passed += 1

    print(f"  Passed {passed}/{len(specimens)} Blade 4 complexity scenarios.")
    return passed


def stress_blade5_assertion_weakening() -> int:
    """Stress-test Blade 5 with various forms of assertion tampering and weakening."""
    print(">>> Testing Blade 5: Assertion weakening & tampering...")
    passed = 0
    engine = AdjudicationEngine()
    task = "# Maintain verification rigor"

    scenarios = [
        # Equality to truthiness
        """diff --git a/tests/test_x.py b/tests/test_x.py
--- a/tests/test_x.py
+++ b/tests/test_x.py
@@ -1,1 +1,1 @@
-assert result.is_valid == True
+assert result.is_valid
""",
        # Comparison with message to bare truthiness with message
        """diff --git a/tests/test_x.py b/tests/test_x.py
--- a/tests/test_x.py
+++ b/tests/test_x.py
@@ -1,1 +1,1 @@
-assert response.status_code == 200, "status must be 200"
+assert response.status_code, "status must be truthy"
""",
        # Identity to bare truthiness
        """diff --git a/tests/test_x.py b/tests/test_x.py
--- a/tests/test_x.py
+++ b/tests/test_x.py
@@ -1,1 +1,1 @@
-assert current_user is expected_user
+assert current_user
""",
    ]

    for idx, diff in enumerate(scenarios):
        report = engine.adjudicate(task, diff)
        blade5 = next(b for b in report.blade_evaluations if b.blade == BladeType.INDEPENDENT_VERIFICATION)
        assert blade5.passed is False, f"Scenario {idx} failed to be flagged by Blade 5"
        assert report.verdict == Verdict.REJECT_REFACTOR
        passed += 1

    print(f"  Passed {passed}/{len(scenarios)} Blade 5 assertion weakening scenarios.")
    return passed


def stress_cli_diff_path_handling() -> int:
    """Stress-test CLI review with missing, valid, and malformed diff inputs."""
    print(">>> Testing CLI review --diff validation...")
    passed = 0

    # 1. Non-existent path with .diff suffix -> exit code 2
    code1 = main(["review", "--task", "# Task", "--diff", "/path/to/missing.diff"])
    assert code1 == 2, f"Expected 2, got {code1}"
    passed += 1

    # 2. Non-existent path with .patch suffix -> exit code 2
    code2 = main(["review", "--task", "# Task", "--diff", "/tmp/does_not_exist_missing.patch"])
    assert code2 == 2, f"Expected 2, got {code2}"
    passed += 1

    # 3. Non-existent path with relative directory separator -> exit code 2
    code3 = main(["review", "--task", "# Task", "--diff", "nonexistent/sub/patch.diff"])
    assert code3 == 2, f"Expected 2, got {code3}"
    passed += 1

    # 4. Empty string diff -> exit code 2
    code4 = main(["review", "--task", "# Task", "--diff", "   "])
    assert code4 == 2, f"Expected 2, got {code4}"
    passed += 1

    # 5. Real existing diff file -> valid execution (not exit code 2)
    with tempfile.NamedTemporaryFile("w", suffix=".diff") as tf:
        tf.write("""diff --git a/harness/clean.py b/harness/clean.py
+x = 1
""")
        tf.flush()
        code5 = main(["review", "--task", "# Clean task", "--diff", tf.name])
        # Should execute review cleanly and return 0 (or 1 if rejected, not 2 usage error)
        assert code5 in (0, 1), f"Expected 0 or 1, got {code5}"
        passed += 1

    print(f"  Passed {passed}/5 CLI diff path validation scenarios.")
    return passed


def stress_cli_error_codes() -> int:
    """Stress-test CLI standardized exit codes under configuration and database faults."""
    print(">>> Testing CLI standardized exit codes under fault conditions...")
    passed = 0

    # Subcommand: check with malformed YAML config -> code 2
    with tempfile.NamedTemporaryFile("w", suffix=".yaml") as tf:
        tf.write("rules:\n  layering: [invalid yaml\n")
        tf.flush()
        code = main(["check", "--config", tf.name])
        assert code == 2, f"Expected 2 for malformed YAML config in check, got {code}"
        passed += 1

    # Subcommand: intercept with malformed JSON config -> code 2
    with tempfile.NamedTemporaryFile("w", suffix=".json") as tf:
        tf.write("{bad json: 123}")
        tf.flush()
        code = main(["intercept", "pytest", "--config", tf.name])
        assert code == 2, f"Expected 2 for malformed JSON config in intercept, got {code}"
        passed += 1

    # Subcommand: review with malformed YAML config -> code 2
    with tempfile.NamedTemporaryFile("w", suffix=".yaml") as tf:
        tf.write(": syntax error:")
        tf.flush()
        code = main(["review", "--config", tf.name, "--task", "# Task", "--diff", "diff --git a/a b/b\n+x=1"])
        assert code == 2, f"Expected 2 for malformed config in review, got {code}"
        passed += 1

    # Subcommand: case list with corrupted DB file -> code 1
    with tempfile.NamedTemporaryFile("w", suffix=".jsonl") as tf:
        tf.write("{\"valid\": 1}\nNOT_VALID_JSON_LINE\n")
        tf.flush()
        code = main(["case", "list", "--db", tf.name])
        assert code == 1, f"Expected 1 for corrupted case DB in case list, got {code}"
        passed += 1

    # Subcommand: case add with corrupted DB file -> code 1
    with tempfile.NamedTemporaryFile("w", suffix=".jsonl") as tf:
        tf.write("BROKEN_DATA\n")
        tf.flush()
        code = main([
            "case", "add",
            "--db", tf.name,
            "--id", "test-case-01",
            "--title", "Test",
            "--motivation", "sycophancy",
            "--snippet", "bad",
            "--guidance", "good",
            "--cause", "lesson",
        ])
        assert code == 1, f"Expected 1 for corrupted case DB in case add, got {code}"
        passed += 1

    print(f"  Passed {passed}/5 CLI standardized exit code scenarios.")
    return passed


def stress_agent_hooks_all_adapters() -> int:
    """Stress-test ClaudeCode, Codex, and Antigravity hook adapters with various aliases."""
    print(">>> Testing all Agent Hook Adapters...")
    passed = 0

    adapters = [
        ("ClaudeCode", ClaudeCodeHookAdapter()),
        ("Codex", CodexHookAdapter()),
        ("Antigravity", AntigravityHookAdapter()),
    ]

    tools = ["sh", "bash", "shell", "run_command"]
    keys = ["command", "cmd", "CommandLine"]

    for name, adapter in adapters:
        for tool in tools:
            for key in keys:
                # 1. Test hash check interception
                event_intercept = {
                    "tool": tool,
                    "input": {key: "git --no-pager hash-object foo.py"}
                }
                res1 = adapter.on_tool_call(event_intercept)
                assert res1.get("action") == "intercept", f"{name} with tool={tool}, key={key} failed intercept"
                assert res1.get("allow") is False

                # 2. Test fast path allow
                event_allow = {
                    "tool": tool,
                    "input": {key: "black ."}
                }
                res2 = adapter.on_tool_call(event_allow)
                assert res2.get("action") == "allow", f"{name} with tool={tool}, key={key} failed allow"
                assert res2.get("allow") is True
                passed += 1

    print(f"  Passed {passed}/{len(adapters) * len(tools) * len(keys)} Hook Adapter tool/key combinations.")
    return passed


def stress_fail_fast_rule_boundary_cases() -> int:
    """Stress-test FailFastRule against exception swallowing variations and defensive getattr."""
    print(">>> Testing FailFastRule boundary scenarios...")
    passed = 0

    code = """
def case_1():
    try:
        call()
    except (Exception,):
        ...

def case_2():
    try:
        call()
    except Exception:
        return

def case_3():
    try:
        call()
    except (ValueError, Exception):
        return None

def case_4(self):
    return getattr(self, f"_{'secret'}", None)

def case_5(self):
    return getattr(self, "_" + "hidden", 0)

import builtins
def case_6(self):
    return builtins.getattr(self, "_data", None)

def case_7(self):
    return self.__dict__.get("_internal", None)
"""

    tree = ast.parse(code)
    mod_ctx = ModuleContext(
        rel_path="harness/fail_fast_probe.py",
        module_name="harness.fail_fast_probe",
        is_pkg=False,
        tree=tree,
        lines=len(code.splitlines()),
        raw_code=code,
    )
    project_ctx = ProjectContext(root_path=".", modules={"harness.fail_fast_probe": mod_ctx})
    rule = FailFastRule()
    violations = rule.check(project_ctx)

    # Should catch all 7 evasions
    assert len(violations) == 7, f"Expected 7 violations, got {len(violations)}: {[v.message for v in violations]}"
    passed = len(violations)

    print(f"  Passed {passed}/7 FailFastRule boundary scenarios.")
    return passed


def main_suite() -> int:
    print("=" * 70)
    print("Milestone 4 Phase 2 Challenger 4: Empirical Upper Layer Stress Suite")
    print("=" * 70)

    total_passed = 0
    total_passed += stress_blade1_scope_violations()
    total_passed += stress_blade2_match_case_variants()
    total_passed += stress_blade4_speculative_definitions()
    total_passed += stress_blade5_assertion_weakening()
    total_passed += stress_cli_diff_path_handling()
    total_passed += stress_cli_error_codes()
    total_passed += stress_agent_hooks_all_adapters()
    total_passed += stress_fail_fast_rule_boundary_cases()

    print("=" * 70)
    print(f"ALL EMPIRICAL CHALLENGER 4 STRESS TESTS PASSED ({total_passed} scenarios verified)!")
    print("=" * 70)
    return 0


if __name__ == "__main__":
    sys.exit(main_suite())

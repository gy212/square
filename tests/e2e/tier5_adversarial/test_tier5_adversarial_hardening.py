"""Tier 5 Adversarial Coverage Hardening and Boundary Remediation Suite.

Combines and expands the adversarial test scenarios from Challengers 1 & 2 across:
- Layer 0: Foundation models, gate status equality, case-insensitivity
- Layer 1: AST parsing, match/case compound statements, tree-sitter polymorphic contract
- Layer 2: Perception, hash ritual options, unconstrained sweeps with coverage, duplicate path normalization, post-verification readers, quote-aware splitting
- Layer 3: Architecture rules, fail-fast exception swallowing & defensive getattr, mechanical slicing, conjunction vocabulary, single-entry primitives, private instance access, heterogeneous ratchet keys
- Layer 4: Surgical blades adjudication, P0 scope violation rejection, match/case sample hardcoding, dummy classes, assertion tampering & weakening
- Layer 6: CLI entrypoint error handling, missing diff path validation, agent hooks aliases & payload keys
"""

import ast
import json
from pathlib import Path
import tempfile
from typing import Any
import pytest

from harness.adjudication.baseline_modeler import AdjudicationEngine
from harness.adjudication.surgical_blades import BladeType
from harness.ast.standard_parser import StandardAstParser
from harness.ast.tree_sitter_adapter import TreeSitterParser
from harness.cli.entrypoint import main
from harness.cli.hooks import ClaudeCodeHookAdapter, evaluate_hook_stdin
from harness.config.schema import CaseConfig, RuleConfig
from harness.foundation.types import ExecutionContext, GateStatus, Verdict
from harness.perception.classifier import CommandClassifier
from harness.perception.router import TieredRouter
from harness.rules.anti_cheat_rule import AntiCheatRule
from harness.rules.cleanliness_rule import DocstringRule, MechanicalSlicingRule
from harness.rules.engine import ModuleContext, ProjectContext, build_project_context
from harness.rules.fail_fast_rule import FailFastRule
from harness.rules.layering_rule import PrivateSymbolRule
from harness.rules.primitives_rule import PrimitivesRule
from harness.rules.ratchet import ratchet


# ==============================================================================
# Layer 0 & 1: Foundation and AST
# ==============================================================================


def test_t5_gate_status_direct_case_insensitive_equality() -> None:
    """GAP-L0-01: Direct comparison of GateStatus enum with strings must be case-insensitive."""
    assert GateStatus.ALLOW == "ALLOW"
    assert GateStatus.ALLOW == "allow"
    assert GateStatus.FAST_PATH == "FAST_PATH"
    assert GateStatus.FAST_PATH == "fast_path"
    assert GateStatus.BLOCK == "block"
    assert GateStatus.ALLOW != "block"


def test_t5_match_case_single_line_compression_detected() -> None:
    """GAP-L1-01: ast.Match and ast.match_case must be detected as compound statements."""
    parser = StandardAstParser()
    code = """
match x:
    case 1: do_step1()
    case 2: do_step2()
"""
    violations = parser.detect_anti_cheating_source(code)
    assert len(violations) >= 2
    rule_names = {v.rule_name for v in violations}
    assert "anti_cheat_compression.single_line_compound" in rule_names


def test_t5_tree_sitter_adapter_implements_anti_cheating_interface() -> None:
    """GAP-L1-02: TreeSitterParser must implement detect_anti_cheating_source polymorphic interface."""
    ts_parser = TreeSitterParser()
    rule = AntiCheatRule(parser=ts_parser)  # type: ignore[arg-type]
    violations = rule.check_source("x = 1; y = 2")
    assert len(violations) == 1
    assert "semicolon" in violations[0].rule_name


# ==============================================================================
# Layer 2: Dynamic Perception & Routing
# ==============================================================================


def test_t5_hash_ritual_options_and_runners() -> None:
    """GAP-L2-01: Flags before subcommands, openssl sha256, and busybox must be intercepted."""
    clf = CommandClassifier()
    cmds = [
        "git --no-pager hash-object file.py",
        "openssl sha256 file.py",
        "busybox sha256sum file.py",
    ]
    for cmd in cmds:
        rule, _, _ = clf.classify(cmd)
        assert rule == "purposeless_hash_check", f"Failed to intercept: {cmd}"


def test_t5_unconstrained_test_cov_and_wildcards() -> None:
    """GAP-L2-02: pytest --cov with target and wildcard test targets must be detected."""
    clf = CommandClassifier()
    cmds = [
        "pytest --cov harness tests",
        "pytest tests/*",
        "pytest test/*",
    ]
    for cmd in cmds:
        rule, _, _ = clf.classify(cmd)
        assert rule == "unconstrained_test_run", f"Failed to intercept: {cmd}"


def test_t5_duplicate_verification_path_normalization() -> None:
    """GAP-L2-03: Duplicate check must normalize relative path prefixes and runner variations."""
    clf = CommandClassifier()
    ctx = ExecutionContext(
        command="",
        working_dir="",
        modified_files=(),
        history_commands=("pytest tests/unit/test_foo.py",),
    )
    cmds = [
        "pytest ./tests/unit/test_foo.py",
        "python -m pytest tests/unit/test_foo.py",
    ]
    for cmd in cmds:
        rule, _, _ = clf.classify(cmd, context=ctx)
        assert rule == "duplicate_verification_check", f"Failed to intercept duplicate: {cmd}"


def test_t5_post_verification_reading_utilities() -> None:
    """GAP-L2-04: Legitimate post-test source reads are allowed while hashes, duplicate tests, and watch loops are blocked."""
    clf = CommandClassifier()
    ctx = ExecutionContext(
        command="",
        working_dir="",
        modified_files=(),
        history_commands=("pytest tests/unit/test_foo.py",),
    )
    allowed_reads = [
        "nl harness/foo.py",
        'sed -n "1,20p" harness/foo.py',
        'awk "{print}" harness/foo.py',
        'grep -n "" harness/foo.py',
    ]
    for cmd in allowed_reads:
        rule, _, _ = clf.classify(cmd, context=ctx)
        assert rule is None, f"Legitimate read should be allowed: {cmd} (got {rule})"

    blocked_cases = [
        ("sha256sum harness/foo.py", "purposeless_hash_check"),
        ("pytest tests/unit/test_foo.py", "duplicate_verification_check"),
        ("watch -n 1 ls", "unconstrained_sweep"),
    ]
    for cmd, expected_rule in blocked_cases:
        rule, _, _ = clf.classify(cmd, context=ctx)
        assert rule == expected_rule, f"Expected {expected_rule} for {cmd}, got {rule}"


def test_t5_quote_aware_command_splitting_and_grep_false_positives() -> None:
    """GAP-L2-05: Semicolons inside quotes must not split, grep strings must not trigger loops."""
    clf = CommandClassifier()

    grep_res = clf.classify('grep "while true" /var/log/syslog')
    assert grep_res[0] is None

    echo_res = clf.classify('echo "May I proceed?" > msg.txt')
    assert echo_res[0] is None

    parts = TieredRouter.split_compound_command('git commit -m "fix: bug; update tests"')
    assert len(parts) == 1
    assert parts[0] == 'git commit -m "fix: bug; update tests"'


# ==============================================================================
# Layer 3: Architecture Rules
# ==============================================================================


def test_t5_fail_fast_exception_swallowing_scenarios() -> None:
    """GAP-L3-01 & Gap 8: Exception tuples, ellipsis, TryStar, and return None must be caught."""
    rule = FailFastRule()
    cases = {
        "tuple_exception": '"""Doc."""\ntry:\n    work()\nexcept (Exception,):\n    pass\n',
        "ellipsis_body": '"""Doc."""\ntry:\n    work()\nexcept Exception:\n    ...\n',
        "naked_except_ellipsis": '"""Doc."""\ntry:\n    work()\nexcept:\n    ...\n',
        "return_none_body": '"""Doc."""\ntry:\n    work()\nexcept Exception:\n    return None\n',
    }
    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)
        pkg = root / "harness"
        pkg.mkdir()
        for name, code in cases.items():
            (pkg / f"{name}.py").write_text(code)

        ctx = build_project_context(root, scan_dirs=("harness",))
        violations = rule.check(ctx)
        caught = {Path(v.path).stem for v in violations}
        for name in cases:
            assert name in caught, f"Failed to catch exception swallowing in: {name}"


def test_t5_fail_fast_defensive_getattr_scenarios() -> None:
    """GAP-L3-02: builtins.getattr, f-string/binop attr, and __dict__.get must be caught."""
    rule = FailFastRule()
    cases = {
        "builtins_getattr": '"""Doc."""\nimport builtins\ndef f(o):\n    return builtins.getattr(o, "_p", None)\n',
        "fstring_getattr": '"""Doc."""\ndef f(o):\n    return getattr(o, f"_{\'p\'}", None)\n',
        "binop_getattr": '"""Doc."""\ndef f(o):\n    return getattr(o, "_" + "p", None)\n',
        "dict_get_private": '"""Doc."""\ndef f(o):\n    return o.__dict__.get("_p", None)\n',
    }
    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)
        pkg = root / "harness"
        pkg.mkdir()
        for name, code in cases.items():
            (pkg / f"{name}.py").write_text(code)

        ctx = build_project_context(root, scan_dirs=("harness",))
        violations = rule.check(ctx)
        caught = {Path(v.path).stem for v in violations}
        for name in cases:
            assert name in caught, f"Failed to catch defensive walling in: {name}"


def test_t5_mechanical_slicing_underscore_number_patterns() -> None:
    """GAP-L3-03: Modules with part_1.py, step_2.py must be caught by MechanicalSlicingRule."""
    rule = MechanicalSlicingRule()
    cases = ["part_1.py", "step_1.py", "part_2.py", "step_2.py"]
    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)
        pkg = root / "harness"
        pkg.mkdir()
        for name in cases:
            (pkg / name).write_text('"""Doc."""\ndef f(): pass\n')

        ctx = build_project_context(root, scan_dirs=("harness",))
        violations = rule.check(ctx)
        caught = {Path(v.path).name for v in violations}
        for name in cases:
            assert name in caught, f"Failed to catch mechanical slice: {name}"


def test_t5_docstring_conjunction_safe_domain_vocabulary() -> None:
    """GAP-L3-04: Legitimate domain words (求和, 总和, 饱和度) must not trigger false positives."""
    rule = DocstringRule()
    cases = {
        "sum_module": '"""求和计算模块。"""\ndef f(): pass\n',
        "total_module": '"""总和汇总服务。"""\ndef f(): pass\n',
        "saturation_module": '"""颜色饱和度调整。"""\ndef f(): pass\n',
    }
    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)
        pkg = root / "harness"
        pkg.mkdir()
        for name, code in cases.items():
            (pkg / f"{name}.py").write_text(code)

        ctx = build_project_context(root, scan_dirs=("harness",))
        violations = rule.check(ctx)
        assert len(violations) == 0, f"False positive in docstring conjunction check: {violations}"


def test_t5_primitives_single_entry_expanded_checks() -> None:
    """GAP-L3-05: from-import, Path.replace, and os.system outside allowlists must be caught without false positives."""
    rule = PrimitivesRule()
    cases = {
        "subp_from_import": '"""Doc."""\nfrom subprocess import run\ndef f():\n    run(["ls"])\n',
        "os_replace_from_import": '"""Doc."""\nfrom os import replace\ndef f():\n    replace("a", "b")\n',
        "pathlib_replace": '"""Doc."""\nfrom pathlib import Path\ndef f():\n    Path("a").replace("b")\n',
        "os_system": '"""Doc."""\nimport os\ndef f():\n    os.system("ls")\n',
    }
    safe_cases = {
        "safe_str_and_dataclass": (
            '"""Doc."""\nfrom dataclasses import dataclass, replace\n'
            '@dataclass(frozen=True)\nclass Cfg:\n    x: int\n'
            'def f(c: Cfg, s: str):\n    return replace(c, x=2), s.replace("a", "b")\n'
        ),
    }
    rule_cfg = RuleConfig(
        atomic_io_allowed_paths=("harness/foundation/atomic_io.py",),
        subprocess_allowed_paths=("harness/cli/",),
    )
    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)
        pkg = root / "harness"
        pkg.mkdir()
        for name, code in {**cases, **safe_cases}.items():
            (pkg / f"{name}.py").write_text(code, encoding="utf-8")

        ctx = build_project_context(root, scan_dirs=("harness",), rule_config=rule_cfg)
        violations = rule.check(ctx)
        caught = {Path(v.path).stem for v in violations}
        for name in cases:
            assert name in caught, f"Failed to catch direct primitive operation: {name}"
        for name in safe_cases:
            assert name not in caught, f"False positive primitive violation on: {name}"


def test_t5_private_symbol_cross_module_instance_access() -> None:
    """GAP-L3-06: Cross-module private method access via class instance must be flagged."""
    code = """\"\"\"Doc.\"\"\"
from harness.perception.classifier import CommandClassifier
def run():
    c = CommandClassifier()
    return c._check_hash_ritual("sha256sum")
"""
    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)
        pkg = root / "harness"
        pkg.mkdir()
        (pkg / "perception").mkdir()
        (pkg / "perception" / "classifier.py").write_text(
            '"""Classifier."""\n\nclass CommandClassifier:\n    def _check_hash_ritual(self, cmd):\n        return None\n',
            encoding="utf-8",
        )
        (pkg / "access_caller.py").write_text(code, encoding="utf-8")
        ctx = build_project_context(root, scan_dirs=("harness",))
        violations = PrivateSymbolRule().check(ctx)
        assert len(violations) >= 1
        assert "Cross-module private attribute access" in violations[0].message


def test_t5_ratchet_heterogeneous_dictionary_keys() -> None:
    """GAP-L3-07: Ratchet comparator must not raise TypeError on non-string or heterogeneous keys."""
    errors = ratchet("test_rule", {"a": 1}, {1: 1, "a": 1})
    assert isinstance(errors, list)


# ==============================================================================
# Layer 4 & 5: Adjudication Blades & Review
# ==============================================================================


def test_t5_root_cause_blade_scope_violation_triggers_reject_refactor() -> None:
    """Challenger 2 Gap 1: Scope violations must trigger REJECT_REFACTOR with P0 cause."""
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
    from harness.adjudication.contract_validator import validate_review_contract

    engine = AdjudicationEngine()
    report = engine.adjudicate(task_spec, diff)
    assert report.verdict == Verdict.REJECT_REFACTOR
    assert "[P0] 修改超出已对齐的作用域范围" in report.markdown_output
    assert "- **宏观驳回证据**：" in report.markdown_output
    assert "- **更简等价方案草图**：" in report.markdown_output
    assert "- **原方案代价对比**：" in report.markdown_output
    assert "- **涉及路径**：`harness/outside/evil.py`" in report.markdown_output
    assert "## 2. 阻断问题清单" not in report.markdown_output
    assert "待整改模块核心变更点" not in report.markdown_output
    assert "file:///" not in report.markdown_output
    assert "## 2. 复审验收标准" in report.markdown_output
    assert "## 3. 复审验收标准" not in report.markdown_output
    assert validate_review_contract(report.markdown_output).valid is True


def test_t5_emit_prompt_dynamically_mounts_tech_stack_packs(tmp_path: Path) -> None:
    """E2E SSOT: review --emit-prompt mounts specs/packs/*.md when present and omits gracefully otherwise."""
    repo_with = tmp_path / "repo_with_packs"
    (repo_with / "specs" / "packs").mkdir(parents=True)
    (repo_with / "specs" / "packs" / "python_cli.md").write_text(
        "# Python / CLI 样例包\n\n- E2E_DYNAMIC_PACK_MARKER\n",
        encoding="utf-8",
    )
    (repo_with / "app").mkdir()
    (repo_with / "app" / "core.py").write_text('"""Core."""\n\nVAL = 1\n', encoding="utf-8")

    diff = "diff --git a/app/core.py b/app/core.py\n+VAL = 1\n"
    engine = AdjudicationEngine(rule_config=RuleConfig(allowed_layers=()))
    rep_with = engine.adjudicate("更新核心常量", diff, repo_root=repo_with)
    assert "E2E_DYNAMIC_PACK_MARKER" in rep_with.prompt_bundle_markdown
    assert "## 技术栈边界样例附录（SSOT 动态挂载）" in rep_with.prompt_bundle_markdown

    repo_without = tmp_path / "external_repo"
    (repo_without / "app").mkdir(parents=True)
    (repo_without / "app" / "core.py").write_text('"""Core."""\n\nVAL = 1\n', encoding="utf-8")
    rep_without = engine.adjudicate("外部仓库更新", diff, repo_root=repo_without)
    assert rep_without.verdict == Verdict.MERGE
    assert "## 技术栈边界样例附录（SSOT 动态挂载）" not in rep_without.prompt_bundle_markdown


def test_t5_match_case_sample_hardcoding_rejected(tmp_path: Path) -> None:
    """Challenger 2 Gap 2: Structural cleanliness violation (mechanical slicing / junk drawer) rejected by Blade 2."""
    (tmp_path / "harness" / "domain").mkdir(parents=True)
    (tmp_path / "harness" / "domain" / "handler_part2.py").write_text(
        '"""机械拆分模块。"""\n\ndef handle(item):\n    return item\n',
        encoding="utf-8",
    )
    task_spec = "# Support dynamic input types"
    diff = """diff --git a/harness/domain/handler_part2.py b/harness/domain/handler_part2.py
new file mode 100644
--- /dev/null
+++ b/harness/domain/handler_part2.py
@@ -0,0 +1,4 @@
+\"\"\"机械拆分模块。\"\"\"
+def handle(item):
+    return item
"""
    engine = AdjudicationEngine()
    report = engine.adjudicate(task_spec, diff, repo_root=tmp_path)
    blade_results = {b.blade: b.passed for b in report.blade_evaluations}
    assert blade_results[BladeType.ABSTRACTION_GRANULARITY] is False
    assert report.verdict == Verdict.REJECT_REFACTOR


def test_t5_speculative_dummy_classes_rejected_in_blade4(tmp_path: Path) -> None:
    """Challenger 2 Gap 3: Compression cheating and stop-loss missing counterexample rejected in Blade 4."""
    (tmp_path / "harness" / "domain").mkdir(parents=True)
    (tmp_path / "harness" / "domain" / "workflow.py").write_text(
        '"""Workflow module."""\n\ndef run():\n    a = 1; b = 2\n    return a + b\n',
        encoding="utf-8",
    )
    task_spec = "# Implement core workflow"
    diff = """diff --git a/harness/domain/workflow.py b/harness/domain/workflow.py
new file mode 100644
--- /dev/null
+++ b/harness/domain/workflow.py
@@ -0,0 +1,4 @@
+\"\"\"Workflow module.\"\"\"
+def run():
+    a = 1; b = 2
+    return a + b
"""
    engine = AdjudicationEngine()
    report = engine.adjudicate(task_spec, diff, repo_root=tmp_path)
    blade_results = {b.blade: b.passed for b in report.blade_evaluations}
    assert blade_results[BladeType.COMPLEXITY_ROI] is False
    assert report.verdict == Verdict.HOLD and "### [P0-1]" in report.markdown_output


def test_t5_assertion_weakening_truthiness_caught_in_blade5() -> None:
    """Challenger 2 Gap 4: Tampering assertion to bare truthiness check must fail Blade 5."""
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
    assert report.verdict == Verdict.HOLD and "### [P0-1]" in report.markdown_output


# ==============================================================================
# Layer 6: CLI & Hooks Integration
# ==============================================================================


def test_t5_cli_review_nonexistent_diff_file_returns_code_2() -> None:
    """Challenger 2 Gap 5: Non-existent diff file path must return usage error code 2."""
    code = main(["review", "--task", "# Task", "--diff", "/non/existent/patch.diff"])
    assert code == 2


def test_t5_cli_malformed_config_returns_code_2() -> None:
    """Challenger 2 Gap 6: Malformed config must exit with code 2 without unhandled traceback."""
    with tempfile.NamedTemporaryFile("w", suffix=".json") as f:
        f.write("{broken json")
        f.flush()
        code = main(["check", "--config", f.name])
        assert code == 2


def test_t5_cli_corrupted_case_db_returns_code_1() -> None:
    """Challenger 2 Gap 6: Corrupted cases database must exit with code 1 without crash."""
    with tempfile.NamedTemporaryFile("w", suffix=".jsonl") as f:
        f.write("corrupted line\n")
        f.flush()
        code = main(["case", "list", "--db", f.name])
        assert code == 1


def test_t5_hook_tool_and_command_aliases() -> None:
    """Challenger 2 Gap 7: sh tool alias and CommandLine/cmd input keys must be intercepted."""
    adapter = ClaudeCodeHookAdapter()
    res1 = adapter.on_tool_call({"tool": "bash", "input": {"CommandLine": "sha256sum secret.txt"}})
    assert res1["action"] == "intercept"
    res2 = adapter.on_tool_call({"tool": "bash", "input": {"cmd": "sha256sum secret.txt"}})
    assert res2["action"] == "intercept"
    res3 = adapter.on_tool_call({"tool": "sh", "input": {"command": "sha256sum secret.txt"}})
    assert res3["action"] == "intercept"


def test_t5_cli_review_repo_residual_emit_prompt_and_json(
    sandbox_env: Any,
) -> None:
    """E2E CLI review --repo blocks residual cross-file refs, emits prompt bundle, and outputs JSON."""
    sandbox_env.write_file(
        "pkg/service.py",
        '"""Service module."""\n\ndef new_fn() -> int:\n    return 1\n',
    )
    sandbox_env.write_file(
        "pkg/caller.py",
        '"""Caller module."""\n\nfrom pkg.service import old_fn\n\n'
        "def run() -> int:\n    return old_fn()\n",
    )
    task_file = sandbox_env.write_file("task.md", "# Replace old_fn with new_fn\n")
    diff_file = sandbox_env.write_file(
        "patch.diff",
        "diff --git a/pkg/service.py b/pkg/service.py\n"
        "--- a/pkg/service.py\n"
        "+++ b/pkg/service.py\n"
        "@@ -1,4 +1,4 @@\n"
        "-def old_fn() -> int:\n"
        "-    return 0\n"
        "+def new_fn() -> int:\n"
        "+    return 1\n",
    )

    code_block, out_block, _ = sandbox_env.run_cli(
        [
            "review",
            "--task-spec",
            str(task_file),
            "--diff",
            str(diff_file),
            "--repo",
            ".",
            "--format",
            "json",
        ]
    )
    assert code_block == 1
    payload = json.loads(out_block)
    assert payload["verdict"] == "hold"
    assert "pkg/caller.py" in out_block

    code_prompt, out_prompt, _ = sandbox_env.run_cli(
        [
            "review",
            "--task-spec",
            str(task_file),
            "--diff",
            str(diff_file),
            "--repo",
            ".",
            "--emit-prompt",
        ]
    )
    assert code_prompt == 0
    assert "pkg/caller.py" in out_prompt


def test_t5_cli_baseline_and_check_ratchet_e2e(
    sandbox_env: Any,
) -> None:
    """E2E CLI baseline & check enforce ratchet stability across line shifts and debt tightening."""
    sandbox_env.write_file(
        "app/worker.py",
        '"""Worker module."""\n\ndef ok() -> int:\n    try:\n        return 1\n    except Exception:\n        pass\n',
    )
    code_base, _, _ = sandbox_env.run_cli(["baseline", "."])
    assert code_base == 0
    assert sandbox_env.file_exists(".harness-baseline.json")

    # Line shift above violation remains passing against baseline
    sandbox_env.write_file(
        "app/worker.py",
        '"""Worker module."""\n\n\n\ndef ok() -> int:\n    try:\n        return 1\n    except Exception:\n        pass\n',
    )
    code_shift, _, _ = sandbox_env.run_cli(["check", "."])
    assert code_shift == 0

    # Fixing old debt triggers tighten prompt (exit 1) until --update-baseline
    sandbox_env.write_file(
        "app/worker.py",
        '"""Worker module."""\n\ndef ok() -> int:\n    return 1\n',
    )
    code_tighten, _, _ = sandbox_env.run_cli(["check", "."])
    assert code_tighten == 1

    code_update, _, _ = sandbox_env.run_cli(["check", ".", "--update-baseline"])
    assert code_update == 0
    code_final, _, _ = sandbox_env.run_cli(["baseline", ".", "--check"])
    assert code_final == 0


def test_t5_cli_case_export_and_hook_hint_e2e(
    sandbox_env: Any,
) -> None:
    """E2E CLI case add/export and hook interception inject historical case guidance."""
    code_add, _, _ = sandbox_env.run_cli(
        [
            "case",
            "add",
            "--id",
            "e2e_hash_case",
            "--motivation",
            "defensive_anxiety",
            "--title",
            "Stop Hashing Files",
            "--snippet",
            "sha256sum app.py",
            "--guidance",
            "Run targeted pytest instead",
        ]
    )
    assert code_add == 0
    assert sandbox_env.file_exists(".harness/cases.jsonl")

    code_exp, out_exp, _ = sandbox_env.run_cli(["case", "export", "--limit", "2"])
    assert code_exp == 0
    assert "Stop Hashing Files" in out_exp

    hook_payload = {
        "hook_event_name": "PreToolUse",
        "tool_name": "Bash",
        "tool_input": {"command": "sha256sum app.py"},
        "cwd": str(sandbox_env.root_dir),
    }
    hook_decision = evaluate_hook_stdin(
        hook_payload, agent="claude", case_config=CaseConfig()
    )
    hook_out = hook_decision["hookSpecificOutput"]
    assert hook_out["hookEventName"] == "PreToolUse"
    assert hook_out["permissionDecision"] == "deny"
    assert "decision" not in hook_decision
    assert "Stop Hashing Files" in hook_out["permissionDecisionReason"]

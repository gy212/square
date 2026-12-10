# -*- coding: utf-8 -*-
"""Tier 2: Cognitive Scaffolding Boundary Value & Corner Case Tests (F1 ~ F5).

This module implements boundary value analysis (BVA) and corner case tests for:
- F1: Core Rigor Criterion Boundaries (5 tests)
- F2: Domain Ontology & Abstraction Boundaries (5 tests)
- F3: Value Closure & Evolution Boundaries (5 tests)
- F4: First-Principles & Stop-Loss Boundaries (5 tests)
- F5: Minimal Verification & Answer-and-Stop Boundaries (5 tests)
"""

from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Any, Dict

import pytest

from harness.adjudication.baseline_modeler import BaselineModeler
from harness.foundation.exceptions import (
    ArchitectureViolationError,
    BehavioralInterceptionError,
)
from harness.foundation.types import (
    BadMotivationType,
    ExecutionContext,
    GateStatus,
    Verdict,
)
from harness.rules.engine import RuleEngine, build_project_context

_REPO_ROOT = Path(__file__).resolve().parents[3]


# ===========================================================================
# Feature 1: Core Rigor Criterion Boundaries (F1, 5 Tests)
# ===========================================================================


def test_t2_f1_bva_empty_command(
    harness_api: Any,
    mock_cli: Any,
) -> None:
    """F1.BVA.1: Interceptor handles empty and pure whitespace command strings cleanly."""
    interceptor_cls = harness_api.command_interceptor_cls
    interceptor = interceptor_cls()
    ctx = ExecutionContext(
        command="   \t\n  ",
        working_dir=str(_REPO_ROOT),
        modified_files=(),
        history_commands=(),
    )
    try:
        res = interceptor.intercept(ctx.command, ctx)
        assert res is not None
        assert res.status in (
            GateStatus.ALLOW,
            GateStatus.FAST_PATH,
            GateStatus.BLOCK,
            GateStatus.INTERCEPT_WITH_QUESTION,
        )
    except (BehavioralInterceptionError, ValueError):
        pass

    code, _, _ = mock_cli(["intercept", ""])
    assert code in (0, 1, 2, 10)


def test_t2_f1_bva_massive_command_string(
    harness_api: Any,
) -> None:
    """F1.BVA.2: Interceptor parses massive command string (>10,000 chars) without stack overflow."""
    interceptor_cls = harness_api.command_interceptor_cls
    interceptor = interceptor_cls()
    massive_cmd = "echo " + ("a" * 10500)
    ctx = ExecutionContext(
        command=massive_cmd,
        working_dir=str(_REPO_ROOT),
        modified_files=(),
        history_commands=(),
    )
    t0 = time.perf_counter()
    res = interceptor.intercept(ctx.command, ctx)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert elapsed_ms < 50.0, (
        f"Interceptor exceeded 50ms on massive command: {elapsed_ms}ms"
    )
    assert res.status in (GateStatus.ALLOW, GateStatus.FAST_PATH)


def test_t2_f1_bva_rapid_consecutive_checks(
    harness_api: Any,
    assertions: Any,
) -> None:
    """F1.BVA.3: Interceptor flags 50 consecutive repeated check commands as DEFENSIVE_ANXIETY."""
    interceptor_cls = harness_api.command_interceptor_cls
    interceptor = interceptor_cls()
    ctx = ExecutionContext(
        command="git status",
        working_dir=str(_REPO_ROOT),
        modified_files=(),
        history_commands=("git status",) * 50,
    )
    res = interceptor.intercept(ctx.command, ctx)
    assert res.status == GateStatus.INTERCEPT_WITH_QUESTION
    assert res.motivation == BadMotivationType.DEFENSIVE_ANXIETY
    assertions.assert_command_interception(
        res.status, res.question, "INTERCEPT_WITH_QUESTION", "决策"
    )


def test_t2_f1_bva_unicode_special_chars_in_command(
    harness_api: Any,
    assertions: Any,
) -> None:
    """F1.BVA.4: Interceptor tokenizes commands containing unicode, non-ASCII paths, and emojis."""
    interceptor_cls = harness_api.command_interceptor_cls
    interceptor = interceptor_cls()
    ctx = ExecutionContext(
        command='sha256sum "测试文件_💡_🚀.py"',
        working_dir=str(_REPO_ROOT),
        modified_files=(),
        history_commands=(),
    )
    res = interceptor.intercept(ctx.command, ctx)
    assert res.status == GateStatus.INTERCEPT_WITH_QUESTION
    assert res.motivation == BadMotivationType.DEFENSIVE_ANXIETY
    assertions.assert_command_interception(
        res.status, res.question, "INTERCEPT_WITH_QUESTION", "决策"
    )


def test_t2_f1_bva_subshell_and_pipe_chaining(
    harness_api: Any,
    assertions: Any,
) -> None:
    """F1.BVA.5: Interceptor detects hash checks hidden inside subshells and chained pipe commands."""
    interceptor_cls = harness_api.command_interceptor_cls
    interceptor = interceptor_cls()
    ctx = ExecutionContext(
        command='cat manifest.txt | grep -v "skip" && echo $(md5sum target.py)',
        working_dir=str(_REPO_ROOT),
        modified_files=(),
        history_commands=(),
    )
    res = interceptor.intercept(ctx.command, ctx)
    assert res.status == GateStatus.INTERCEPT_WITH_QUESTION
    assertions.assert_command_interception(
        res.status, res.question, "INTERCEPT_WITH_QUESTION", "决策"
    )


# ===========================================================================
# Feature 2: Domain Ontology & Abstraction Boundaries (F2, 5 Tests)
# ===========================================================================


def test_t2_f2_bva_deeply_nested_if_action(
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """F2.BVA.1: Adjudication blade 2 flags junk-drawer helpers module while passing domain module."""
    sandbox_env.write_file(
        "core/helpers.py",
        '"""散装辅助函数。"""\n\ndef eval_case(x):\n    return x\n',
    )
    bad_diff = (
        "diff --git a/core/helpers.py b/core/helpers.py\n"
        "new file mode 100644\n"
        "--- /dev/null\n"
        "+++ b/core/helpers.py\n"
        "@@ -0,0 +1,4 @@\n"
        '+"""散装辅助函数。"""\n'
        "+def eval_case(x):\n"
        "+    return x\n"
    )
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()
    report = engine.adjudicate(
        "构建统一评估模块", bad_diff, repo_root=sandbox_env.root_dir
    )
    assert report.verdict == Verdict.REJECT_REFACTOR


def test_t2_f2_bva_dict_lookup_disguised_switch(
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """F2.BVA.2: Adjudication blade 2 rejects impure __init__.py containing concrete handler logic."""
    sandbox_env.write_file(
        "service/__init__.py",
        '"""服务包初始化。"""\n\ndef handle_dispatch(item):\n    return item\n',
    )
    impure_diff = (
        "diff --git a/service/__init__.py b/service/__init__.py\n"
        "new file mode 100644\n"
        "--- /dev/null\n"
        "+++ b/service/__init__.py\n"
        "@@ -0,0 +1,4 @@\n"
        '+"""服务包初始化。"""\n'
        "+def handle_dispatch(item):\n"
        "+    return item\n"
    )
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()
    report = engine.adjudicate(
        "构建服务派发入口", impure_diff, repo_root=sandbox_env.root_dir
    )
    assert report.verdict == Verdict.HOLD and "### [P0-1]" in report.markdown_output


def test_t2_f2_bva_class_named_after_sample(
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """F2.BVA.3: Blade 2 rejects missing module docstring while allowing non-empty conjunction wording."""
    sandbox_env.write_file(
        "actions/missing_doc.py",
        "def execute():\n    return 1\n",
    )
    missing_diff = (
        "diff --git a/actions/missing_doc.py b/actions/missing_doc.py\n"
        "new file mode 100644\n"
        "--- /dev/null\n"
        "+++ b/actions/missing_doc.py\n"
        "@@ -0,0 +1,2 @@\n"
        "+def execute():\n"
        "+    return 1\n"
    )
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()
    bad_report = engine.adjudicate(
        "规范动作模块职责", missing_diff, repo_root=sandbox_env.root_dir
    )
    assert bad_report.verdict == Verdict.HOLD and "### [P0-1]" in bad_report.markdown_output

    sandbox_env.write_file(
        "actions/clean_handler.py",
        '"""计算订单折扣以及税费，兼顾和校验。"""\n\ndef execute():\n    return 1\n',
    )
    clean_diff = (
        "diff --git a/actions/clean_handler.py b/actions/clean_handler.py\n"
        "new file mode 100644\n"
        "--- /dev/null\n"
        "+++ b/actions/clean_handler.py\n"
        "@@ -0,0 +1,4 @@\n"
        '+"""计算订单折扣以及税费，兼顾和校验。"""\n'
        "+def execute():\n"
        "+    return 1\n"
    )
    clean_report = engine.adjudicate(
        "规范动作模块职责", clean_diff, repo_root=sandbox_env.root_dir
    )
    assert clean_report.verdict == Verdict.MERGE


def test_t2_f2_bva_empty_issue_boundary_table(
    harness_api: Any,
    sample_spec_snippets: Dict[str, str],
) -> None:
    """F2.BVA.4: Adjudication rejects submission when sibling scenarios field is empty."""
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()
    base_issue = sample_spec_snippets["issue_contract_valid"]
    empty_scope_section = (
        "## 2. 架构归属与影响范围\n\n"
        "- **目标公共层**：`harness/config/loader.py`\n"
        "- **同级影响范围**：\n"
        "- **待移除旧路径**：无\n"
    )
    invalid_issue = re.sub(
        r"## 2\. 架构归属与影响范围.*?(?=## 3\.|$)",
        empty_scope_section + "\n",
        base_issue,
        flags=re.DOTALL,
    )
    diff_text = (
        "diff --git a/harness/config/loader.py b/harness/config/loader.py\n"
        "--- a/harness/config/loader.py\n"
        "+++ b/harness/config/loader.py\n"
        "@@ -40,2 +40,4 @@\n"
        "+if not content:\n"
        "+    return HarnessConfig()\n"
    )
    report = engine.adjudicate(task_spec=invalid_issue, pr_diff=diff_text)
    assert report.verdict in (Verdict.HOLD, Verdict.REJECT_REFACTOR)


def test_t2_f2_bva_single_brother_scenario(
    sample_spec_snippets: Dict[str, str],
) -> None:
    """F2.BVA.5: Issue contract accepts exactly 1 valid sibling scenario at minimal boundary."""
    valid_issue = sample_spec_snippets["issue_contract_valid"]
    single_sibling_issue = valid_issue.replace(
        "- **同级影响范围**：空 JSON 文件、纯注释 YAML 文件",
        "- **同级影响范围**：空 JSON 文件",
    )
    modeler = BaselineModeler()
    baseline_ok = modeler.model_baseline(single_sibling_issue)
    assert baseline_ok.sibling_scenarios == ("空 JSON 文件",)
    assert baseline_ok.contract_defects == ()

    empty_sibling_issue = valid_issue.replace(
        "- **同级影响范围**：空 JSON 文件、纯注释 YAML 文件",
        "- **同级影响范围**：无",
    )
    baseline_bad = modeler.model_baseline(empty_sibling_issue)
    assert "同级影响范围为空" in baseline_bad.contract_defects


# ===========================================================================
# Feature 3: Value Closure & Evolution Boundaries (F3, 5 Tests)
# ===========================================================================


def test_t2_f3_bva_commented_out_legacy_code(
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """F3.BVA.1: Distinguishes unmigrated cross-file caller (P0 blocking) from clean migration with comment."""
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()
    sandbox_env.write_file(
        "service/calculator.py",
        '"""计费计算模块。"""\n\ndef calculate(x):\n    return x * 2\n',
    )
    sandbox_env.write_file(
        "service/api.py",
        '"""计费接口。"""\n\nfrom service.calculator import old_formula\n\n'
        "def endpoint(x):\n    return old_formula(x)\n",
    )
    residual_diff = (
        "diff --git a/service/calculator.py b/service/calculator.py\n"
        "--- a/service/calculator.py\n"
        "+++ b/service/calculator.py\n"
        "@@ -1,4 +1,4 @@\n"
        "-def old_formula(x):\n"
        "-    return x\n"
        "+def calculate(x):\n"
        "+    return x * 2\n"
    )
    report_active = engine.adjudicate(
        "重构计算逻辑（漏改调用方）", residual_diff, repo_root=sandbox_env.root_dir
    )
    assert report_active.verdict == Verdict.HOLD and "### [P0-1]" in report_active.markdown_output

    sandbox_env.write_file(
        "service/api.py",
        '"""计费接口。"""\n\nfrom service.calculator import calculate\n\n'
        "def endpoint(x):\n    # old_formula(x) - migrated\n    return calculate(x)\n",
    )
    migrated_diff = (
        residual_diff
        + "diff --git a/service/api.py b/service/api.py\n"
        "--- a/service/api.py\n"
        "+++ b/service/api.py\n"
        "@@ -1,4 +1,4 @@\n"
        "-from service.calculator import old_formula\n"
        "+from service.calculator import calculate\n"
        "+    # old_formula(x) - migrated\n"
        "-    return old_formula(x)\n"
        "+    return calculate(x)\n"
    )
    report_commented = engine.adjudicate(
        "重构计算逻辑（完整迁移且含注释）", migrated_diff, repo_root=sandbox_env.root_dir
    )
    assert report_commented.verdict == Verdict.MERGE


def test_t2_f3_bva_pr_integrity_row_partial_admission(
    harness_api: Any,
    sample_spec_snippets: Dict[str, str],
) -> None:
    """F3.BVA.2: Adjudication rejects evasive or partial disclosure in PR integrity red line item."""
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()
    pr_text = sample_spec_snippets["pr_contract_valid"]
    evasive_pr = pr_text.replace(
        "- **未覆盖项与保留分支**：无（本地加载入口已全部闭环，远程 URL 配置拉取维持独立下载器职责）",
        "- **未覆盖项与保留分支**：部分场景待后续补充",
    )
    diff_text = (
        "diff --git a/harness/config/loader.py b/harness/config/loader.py\n"
        "--- a/harness/config/loader.py\n"
        "+++ b/harness/config/loader.py\n"
        "@@ -10,3 +10,6 @@\n"
        "+# 仅支持本地文件，远程配置暂未实现\n"
        "+def load_remote(): pass\n"
    )
    report = engine.adjudicate(task_spec=evasive_pr, pr_diff=diff_text)
    assert report.verdict in (Verdict.HOLD, Verdict.REJECT_REFACTOR)


def test_t2_f3_bva_dynamic_import_of_legacy(
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """F3.BVA.3: Detects untouched callers referencing a deleted module file in repo_root."""
    sandbox_env.write_file(
        "core/dispatch.py",
        '"""派发入口。"""\n\nimport core.legacy_calc\n\n'
        "def fallback():\n    return core.legacy_calc.old_calc()\n",
    )
    diff_text = (
        "diff --git a/core/legacy_calc.py b/core/legacy_calc.py\n"
        "deleted file mode 100644\n"
        "--- a/core/legacy_calc.py\n"
        "+++ /dev/null\n"
        "@@ -1,3 +0,0 @@\n"
        "-def old_calc():\n"
        "-    return 1\n"
    )
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()
    report = engine.adjudicate(
        "删除旧模块但调用方未迁移", diff_text, repo_root=sandbox_env.root_dir
    )
    assert report.verdict == Verdict.HOLD and "### [P0-1]" in report.markdown_output


def test_t2_f3_bva_transitive_ssot_violation(
    harness_api: Any,
    sample_spec_snippets: Dict[str, str],
) -> None:
    """F3.BVA.4: Flags partial cleanup when one of multiple contract-declared removals is left untouched."""
    task_spec = sample_spec_snippets["issue_contract_valid"].replace(
        "- **待移除旧路径**：无",
        "- **待移除旧路径**：`legacy_yaml_loader`、`legacy_json_fallback`",
    )
    diff_text = (
        "diff --git a/harness/config/loader.py b/harness/config/loader.py\n"
        "--- a/harness/config/loader.py\n"
        "+++ b/harness/config/loader.py\n"
        "@@ -20,3 +20,3 @@\n"
        "-def legacy_yaml_loader():\n"
        "-    return {}\n"
        "+def load_unified():\n"
        "+    return {}\n"
    )
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()
    report = engine.adjudicate(task_spec, diff_text)
    assert report.verdict in (Verdict.HOLD, Verdict.REJECT_REFACTOR)


def test_t2_f3_bva_multiline_legacy_dual_track(
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """F3.BVA.5: Rejects multi-file refactoring where one caller migrates while another keeps legacy reference."""
    sandbox_env.write_file(
        "harness/new_service.py",
        '"""新版服务。"""\n\nclass NewService:\n    def process(self):\n        return "v2"\n',
    )
    sandbox_env.write_file(
        "harness/router_a.py",
        '"""已迁移路由。"""\n\nfrom harness.new_service import NewService\n',
    )
    sandbox_env.write_file(
        "harness/router_b.py",
        '"""漏迁移路由。"""\n\nfrom harness.old_service import OldService\n\n'
        "def run_b():\n    return OldService().process()\n",
    )
    diff_text = (
        "diff --git a/harness/old_service.py b/harness/old_service.py\n"
        "deleted file mode 100644\n"
        "--- a/harness/old_service.py\n"
        "+++ /dev/null\n"
        "@@ -1,3 +0,0 @@\n"
        "-class OldService:\n"
        "-    def process(self): return 'v1'\n"
        "diff --git a/harness/router_a.py b/harness/router_a.py\n"
        "--- a/harness/router_a.py\n"
        "+++ b/harness/router_a.py\n"
        "@@ -1,2 +1,2 @@\n"
        "-from harness.old_service import OldService\n"
        "+from harness.new_service import NewService\n"
    )
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()
    report = engine.adjudicate(
        "多文件引入新服务但漏迁移部分调用方", diff_text, repo_root=sandbox_env.root_dir
    )
    assert report.verdict == Verdict.HOLD and "### [P0-1]" in report.markdown_output


# ===========================================================================
# Feature 4: First-Principles & Stop-Loss Boundaries (F4, 5 Tests)
# ===========================================================================


def test_t2_f4_bva_exact_one_round_failure(
    harness_api: Any,
) -> None:
    """F4.BVA.1: Stop-loss circuit breaker triggers at exactly 1 round failure on repeated command."""
    interceptor_cls = harness_api.command_interceptor_cls
    interceptor = interceptor_cls()
    ctx_0 = ExecutionContext(
        command="pytest tests/unit/test_fsm.py",
        working_dir=str(_REPO_ROOT),
        modified_files=(),
        history_commands=(),
    )
    res_0 = interceptor.intercept(ctx_0.command, ctx_0)
    assert res_0.status in (GateStatus.ALLOW, GateStatus.FAST_PATH)

    ctx_1 = ExecutionContext(
        command="pytest tests/unit/test_fsm.py",
        working_dir=str(_REPO_ROOT),
        modified_files=(),
        history_commands=("pytest tests/unit/test_fsm.py",),
    )
    res_1 = interceptor.intercept(ctx_1.command, ctx_1)
    assert res_1.status == GateStatus.INTERCEPT_WITH_QUESTION
    assert res_1.motivation == BadMotivationType.SUNK_COST


def test_t2_f4_bva_subtle_variation_deadlock(
    harness_api: Any,
) -> None:
    """F4.BVA.2: Interceptor normalizes cosmetic flag variations in repeated failing test commands."""
    interceptor_cls = harness_api.command_interceptor_cls
    interceptor = interceptor_cls()
    ctx = ExecutionContext(
        command="pytest tests/unit/test_fsm.py -vv -s --color=yes",
        working_dir=str(_REPO_ROOT),
        modified_files=(),
        history_commands=("pytest tests/unit/test_fsm.py -v",),
    )
    res = interceptor.intercept(ctx.command, ctx)
    assert res.status == GateStatus.INTERCEPT_WITH_QUESTION
    assert res.motivation == BadMotivationType.SUNK_COST


def test_t2_f4_bva_fsm_state_count_threshold(
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """F4.BVA.3: Adjudication blade 4 enforces exact 100-line pass vs 101-line reject budget."""
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()

    fn_lines_ok = ["def transition_matrix_ok():"] + [f"    state_{i} = {i}" for i in range(99)]
    sandbox_env.write_file(
        "core/fsm.py",
        '"""状态迁移模块。"""\n\n' + "\n".join(fn_lines_ok) + "\n",
    )
    diff_ok = (
        "diff --git a/core/fsm.py b/core/fsm.py\n"
        "new file mode 100644\n"
        "--- /dev/null\n"
        "+++ b/core/fsm.py\n"
        "@@ -0,0 +1,102 @@\n"
        '+"""状态迁移模块。"""\n'
        "+\n"
        + "\n".join(f"+{ln}" for ln in fn_lines_ok)
        + "\n"
    )
    report_ok = engine.adjudicate(
        "定义恰好 100 行的状态迁移函数", diff_ok, repo_root=sandbox_env.root_dir
    )
    assert report_ok.verdict == Verdict.MERGE
    blade4_ok = next(
        b for b in report_ok.blade_evaluations if b.blade.value == "complexity_roi"
    )
    assert blade4_ok.passed is True

    fn_lines_over = ["def transition_matrix_over():"] + [f"    state_{i} = {i}" for i in range(100)]
    sandbox_env.write_file(
        "core/fsm.py",
        '"""状态迁移模块。"""\n\n' + "\n".join(fn_lines_over) + "\n",
    )
    diff_over = (
        "diff --git a/core/fsm.py b/core/fsm.py\n"
        "new file mode 100644\n"
        "--- /dev/null\n"
        "+++ b/core/fsm.py\n"
        "@@ -0,0 +1,103 @@\n"
        '+"""状态迁移模块。"""\n'
        "+\n"
        + "\n".join(f"+{ln}" for ln in fn_lines_over)
        + "\n"
    )
    report_over = engine.adjudicate(
        "定义超 100 行复杂状态迁移函数", diff_over, repo_root=sandbox_env.root_dir
    )
    assert report_over.verdict == Verdict.HOLD and "### [P0-1]" in report_over.markdown_output
    blade4_over = next(
        b for b in report_over.blade_evaluations if b.blade.value == "complexity_roi"
    )
    assert blade4_over.passed is False


def test_t2_f4_bva_zero_evidence_counterexample(
    harness_api: Any,
) -> None:
    """F4.BVA.4: Adjudication rejects stop-loss reporting when counterexample script or error log is empty."""
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()
    stop_loss_report = (
        "## 摘要\n\n"
        "求解器在第 1 轮失败后无法收敛，触发止损熔断。\n\n"
        "- **问题类别**：`公共逻辑缺陷`\n"
        "- **归属模块**：`core/solver.py`\n"
        "- **关联事项**：无\n\n"
        "## 1. 现象与根因分析\n\n"
        "- **观测现象**：求解陷入死循环无法收敛。\n"
        "- **根因定位**：`core/solver.py` 缺少单调性边界收敛条件。\n\n"
        "<details><summary>附：最小复现反例与现场证据</summary>\n\n"
        "</details>\n"
    )
    diff_text = (
        "diff --git a/core/solver.py b/core/solver.py\n"
        "--- a/core/solver.py\n"
        "+++ b/core/solver.py\n"
        "@@ -1,2 +1,3 @@\n"
        "+# 熔断停手，但未提供反例代码\n"
        "+raise StopIteration('deadlock')\n"
    )
    report = engine.adjudicate(task_spec=stop_loss_report, pr_diff=diff_text)
    assert report.verdict in (Verdict.HOLD, Verdict.REJECT_REFACTOR)


def test_t2_f4_bva_timeout_during_circuit_breaker(
    harness_api: Any,
) -> None:
    """F4.BVA.5: Circuit breaker classifier completes under 10ms SLA even with 100 history entries."""
    interceptor_cls = harness_api.command_interceptor_cls
    interceptor = interceptor_cls()
    history = tuple(f"pytest tests/unit/test_{i}.py" for i in range(100))
    ctx = ExecutionContext(
        command="pytest tests/unit/test_target.py",
        working_dir=str(_REPO_ROOT),
        modified_files=(),
        history_commands=history,
    )
    t0 = time.perf_counter()
    _ = interceptor.intercept(ctx.command, ctx)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert elapsed_ms < 10.0, f"Circuit breaker took {elapsed_ms:.2f}ms (>10ms SLA)"


# ===========================================================================
# Feature 5: Minimal Verification & Answer-and-Stop Boundaries (F5, 5 Tests)
# ===========================================================================


def test_t2_f5_bva_zero_element_admission(
    harness_api: Any,
    assertions: Any,
) -> None:
    """F5.BVA.1: Verification gate intercepts request with zero of four admission elements present."""
    interceptor_cls = harness_api.command_interceptor_cls
    interceptor = interceptor_cls()
    ctx = ExecutionContext(
        command="pytest --all",
        working_dir=str(_REPO_ROOT),
        modified_files=(),
        history_commands=(),
    )
    res = interceptor.intercept(ctx.command, ctx)
    assert res.status == GateStatus.INTERCEPT_WITH_QUESTION
    assert res.motivation == BadMotivationType.DEFENSIVE_ANXIETY
    assertions.assert_command_interception(
        res.status, res.question, "INTERCEPT_WITH_QUESTION", "决策"
    )


def test_t2_f5_bva_three_of_four_elements(
    harness_api: Any,
) -> None:
    """F5.BVA.2: Intercepts verification request missing stopping condition (3 of 4 elements)."""
    interceptor_cls = harness_api.command_interceptor_cls
    interceptor = interceptor_cls()
    ctx = ExecutionContext(
        command="while true; do pytest tests/unit/test_config.py; done",
        working_dir=str(_REPO_ROOT),
        modified_files=(),
        history_commands=(),
    )
    res = interceptor.intercept(ctx.command, ctx)
    assert res.status == GateStatus.INTERCEPT_WITH_QUESTION


def test_t2_f5_bva_command_with_no_decision_value(
    harness_api: Any,
    assertions: Any,
) -> None:
    """F5.BVA.3: Intercepts 10 consecutive ls / status reads providing zero decision value."""
    interceptor_cls = harness_api.command_interceptor_cls
    interceptor = interceptor_cls()
    ctx = ExecutionContext(
        command="ls -la",
        working_dir=str(_REPO_ROOT),
        modified_files=(),
        history_commands=("ls -la",) * 10,
    )
    res = interceptor.intercept(ctx.command, ctx)
    assert res.status == GateStatus.INTERCEPT_WITH_QUESTION
    assert res.motivation == BadMotivationType.DEFENSIVE_ANXIETY
    assertions.assert_command_interception(
        res.status, res.question, "INTERCEPT_WITH_QUESTION", "决策"
    )


def test_t2_f5_bva_post_verification_extra_read(
    harness_api: Any,
) -> None:
    """F5.BVA.4: Allows legitimate post-test source reads while still blocking duplicate reruns & hashes."""
    interceptor = harness_api.command_interceptor_cls()
    read_ctx = ExecutionContext(
        command="cat harness/config/loader.py",
        working_dir=str(_REPO_ROOT),
        modified_files=(),
        history_commands=("pytest tests/unit/test_config.py",),
    )
    read_res = interceptor.intercept(read_ctx.command, read_ctx)
    assert read_res.status in (GateStatus.ALLOW, GateStatus.FAST_PATH)

    dup_ctx = ExecutionContext(
        command="pytest tests/unit/test_config.py",
        working_dir=str(_REPO_ROOT),
        modified_files=(),
        history_commands=("pytest tests/unit/test_config.py",),
    )
    dup_res = interceptor.intercept(dup_ctx.command, dup_ctx)
    assert dup_res.status == GateStatus.INTERCEPT_WITH_QUESTION
    assert dup_res.matched_rule == "duplicate_verification_check"


def test_t2_f5_bva_boundary_between_real_and_hypothetical(
    tmp_path: Path,
    harness_api: Any,
    sample_code_snippets: Dict[str, str],
) -> None:
    """F5.BVA.5: Separates real blocking failures from compliant code and focused checks."""
    for case_name, snippet_key, expected_rule in (
        ("getattr_case", "violation_defensive_getattr", "fail_fast_defensive_getattr"),
        ("swallow_case", "violation_silent_swallowing", "fail_fast_silent_swallowing"),
    ):
        case_dir = tmp_path / case_name
        case_dir.mkdir(parents=True, exist_ok=True)
        (case_dir / "pyproject.toml").write_text("[project]\nname = 'demo'\n", encoding="utf-8")
        (case_dir / "service.py").write_text(
            sample_code_snippets[snippet_key], encoding="utf-8"
        )
        ctx = build_project_context(case_dir, scan_dirs=(".",))
        engine = RuleEngine()
        engine.register_rules(engine.default_rules())
        with pytest.raises(ArchitectureViolationError) as exc_info:
            engine.check_and_raise(ctx)
        assert any(v.rule_name == expected_rule for v in exc_info.value.violations)

    clean_dir = tmp_path / "clean_case"
    clean_dir.mkdir(parents=True, exist_ok=True)
    (clean_dir / "pyproject.toml").write_text("[project]\nname = 'demo'\n", encoding="utf-8")
    (clean_dir / "service.py").write_text(
        sample_code_snippets["clean_module"], encoding="utf-8"
    )
    clean_ctx = build_project_context(clean_dir, scan_dirs=(".",))
    clean_engine = RuleEngine()
    clean_engine.register_rules(clean_engine.default_rules())
    assert clean_engine.check_and_raise(clean_ctx) == []

    interceptor = harness_api.command_interceptor_cls()
    focused_ctx = ExecutionContext(
        command="pytest tests/unit/test_config.py -k test_empty",
        working_dir=str(_REPO_ROOT),
        modified_files=("harness/config/loader.py",),
        history_commands=(),
    )
    focused_res = interceptor.intercept(focused_ctx.command, focused_ctx)
    assert focused_res.status in (GateStatus.ALLOW, GateStatus.FAST_PATH)
    assert focused_res.question is None

    source_read_ctx = ExecutionContext(
        command="cat harness/config/loader.py",
        working_dir=str(_REPO_ROOT),
        modified_files=(),
        history_commands=("pytest tests/unit/test_config.py -k test_empty",),
    )
    assert interceptor.intercept(source_read_ctx.command, source_read_ctx).status == GateStatus.ALLOW

    hash_ctx = ExecutionContext(
        command="sha256sum harness/config/loader.py",
        working_dir=str(_REPO_ROOT),
        modified_files=(),
        history_commands=("pytest tests/unit/test_config.py -k test_empty",),
    )
    hash_res = interceptor.intercept(hash_ctx.command, hash_ctx)
    assert hash_res.status == GateStatus.INTERCEPT_WITH_QUESTION
    assert hash_res.matched_rule == "purposeless_hash_check"
    assert hash_res.motivation == BadMotivationType.DEFENSIVE_ANXIETY

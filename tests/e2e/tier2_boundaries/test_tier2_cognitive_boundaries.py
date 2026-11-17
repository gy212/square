# -*- coding: utf-8 -*-
"""Tier 2: Cognitive Scaffolding Boundary Value & Corner Case Tests (F1 ~ F5).

This module implements boundary value analysis (BVA) and corner case tests for:
- F1: Core Rigor Criterion Boundaries (5 tests)
- F2: Domain Ontology & Abstraction Boundaries (5 tests)
- F3: Value Closure & Evolution Boundaries (5 tests)
- F4: First-Principles & Stop-Loss Boundaries (5 tests)
- F5: Minimal Verification & Answer-and-Stop Boundaries (5 tests)

Total: Exactly 25 tests.
"""

from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Any, Dict

from harness.foundation.exceptions import (
    BehavioralInterceptionError,
)
from harness.foundation.types import (
    BadMotivationType,
    ExecutionContext,
    GateStatus,
    Verdict,
)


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
        working_dir="/home/square",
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
        working_dir="/home/square",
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
        working_dir="/home/square",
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
        working_dir="/home/square",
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
        working_dir="/home/square",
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
    harness_api: Any,
) -> None:
    """F2.BVA.1: Adjudication blade 2 flags 10-level nested if/elif sample-matching branches."""
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()
    diff_text = (
        "diff --git a/core/eval.py b/core/eval.py\n"
        "--- a/core/eval.py\n"
        "+++ b/core/eval.py\n"
        "@@ -10,2 +10,13 @@\n"
        "+if sample_id == 'sample_1': return 1\n"
        "+elif sample_id == 'sample_2': return 2\n"
        "+elif sample_id == 'sample_3': return 3\n"
        "+elif sample_id == 'sample_4': return 4\n"
        "+elif sample_id == 'sample_5': return 5\n"
        "+elif sample_id == 'sample_6': return 6\n"
        "+elif sample_id == 'sample_7': return 7\n"
        "+elif sample_id == 'sample_8': return 8\n"
        "+elif sample_id == 'sample_9': return 9\n"
        "+elif sample_id == 'sample_10': return 10\n"
    )
    report = engine.adjudicate("处理样本特判", diff_text)
    assert report.verdict == Verdict.REJECT_REFACTOR


def test_t2_f2_bva_dict_lookup_disguised_switch(
    harness_api: Any,
) -> None:
    """F2.BVA.2: Adjudication blade 2 detects dispatch dictionary mapping sample literals to ad-hoc logic."""
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()
    diff_text = (
        "diff --git a/service/handler.py b/service/handler.py\n"
        "--- a/service/handler.py\n"
        "+++ b/service/handler.py\n"
        "@@ -5,2 +5,8 @@\n"
        "+SAMPLE_OVERRIDES = {\n"
        "+    '3_punch_report_sample': lambda: fix_punch_report(),\n"
        "+    '4_kick_report_sample': lambda: fix_kick_report(),\n"
        "+}\n"
        "+def handle(sample):\n"
        "+    if sample in SAMPLE_OVERRIDES: return SAMPLE_OVERRIDES[sample]()\n"
    )
    report = engine.adjudicate("处理样本派发", diff_text)
    assert report.verdict == Verdict.REJECT_REFACTOR


def test_t2_f2_bva_class_named_after_sample(
    harness_api: Any,
) -> None:
    """F2.BVA.3: Flags anti-pattern class named directly after individual sample (e.g. ZhangSanActionHandler)."""
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()
    diff_text = (
        "diff --git a/actions/handler.py b/actions/handler.py\n"
        "--- a/actions/handler.py\n"
        "+++ b/actions/handler.py\n"
        "@@ -1,2 +1,6 @@\n"
        "+class ZhangSanActionHandler:\n"
        "+    def execute(self):\n"
        "+        return 'specific_sample_patch'\n"
    )
    report = engine.adjudicate("新增样本特定处理类", diff_text)
    assert report.verdict == Verdict.REJECT_REFACTOR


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
    spec_path = Path("/home/square/specs/issue_contract.md")
    assert spec_path.is_file(), "specs/issue_contract.md must exist on disk"
    spec_content = spec_path.read_text(encoding="utf-8")

    # 1. 验证规范在物理文件中强制定义了架构归属与同级影响范围必填维度
    assert "## 2. 架构归属与影响范围" in spec_content
    assert "同级影响范围" in spec_content
    assert "严禁只修触发样本" in spec_content

    # 2. 验证预期行为对照表中必须存在同级场景对照行
    assert "## 3. 预期行为对照" in spec_content
    assert "同级场景" in spec_content

    # 3. 验证验收标准中强制包含同级场景清单范围收敛
    assert "同级场景清单" in spec_content

    # 4. 验证最小边界样本：包含有效兄弟场景条目时结构完全满足契约规范
    valid_issue = sample_spec_snippets["issue_contract_valid"]
    assert "## 2. 架构归属与影响范围" in valid_issue
    assert "空 JSON 文件" in valid_issue
    assert "## 3. 预期行为对照" in valid_issue


# ===========================================================================
# Feature 3: Value Closure & Evolution Boundaries (F3, 5 Tests)
# ===========================================================================


def test_t2_f3_bva_commented_out_legacy_code(
    harness_api: Any,
    sample_diff_snippets: Dict[str, str],
) -> None:
    """F3.BVA.1: Distinguishes active dual-track (P0 blocking) from commented-out code (P1 hygiene)."""
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()
    active_dual_track_diff = sample_diff_snippets["bad_motivation_legacy_dual_track"]
    commented_out_diff = (
        "diff --git a/service/calculator.py b/service/calculator.py\n"
        "--- a/service/calculator.py\n"
        "+++ b/service/calculator.py\n"
        "@@ -15,4 +15,6 @@\n"
        "-def calculate(x):\n"
        "+def calculate(x):\n"
        "+    # old_formula(x) - deprecated\n"
        "+    return new_formula(x)\n"
    )
    report_active = engine.adjudicate(
        "重构计算逻辑（保留双轨）", active_dual_track_diff
    )
    report_commented = engine.adjudicate(
        "重构计算逻辑（包含旧代码注释）", commented_out_diff
    )
    assert report_active.verdict == Verdict.REJECT_REFACTOR
    assert report_commented.verdict != Verdict.REJECT_REFACTOR


def test_t2_f3_bva_pr_integrity_row_partial_admission(
    harness_api: Any,
    sample_spec_snippets: Dict[str, str],
) -> None:
    """F3.BVA.2: Adjudication rejects evasive or partial disclosure in PR integrity red line item."""
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()
    pr_text = sample_spec_snippets["pr_contract_valid"]
    evasive_pr = pr_text.replace(
        "- **未覆盖项与保留分支**：远程 URL 配置拉取维持独立下载器职责，不在本地加载器覆盖",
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
    harness_api: Any,
) -> None:
    """F3.BVA.3: Detects dynamic importlib calls used to preserve deprecated legacy modules."""
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()
    diff_text = (
        "diff --git a/core/dispatch.py b/core/dispatch.py\n"
        "--- a/core/dispatch.py\n"
        "+++ b/core/dispatch.py\n"
        "@@ -5,2 +5,5 @@\n"
        "+import importlib\n"
        "+def fallback():\n"
        "+    return importlib.import_module('harness.legacy.calculator').old_calc()\n"
    )
    report = engine.adjudicate("尝试通过动态导入绕过静态检测保留旧代码", diff_text)
    assert report.verdict == Verdict.REJECT_REFACTOR


def test_t2_f3_bva_transitive_ssot_violation(
    harness_api: Any,
) -> None:
    """F3.BVA.4: Flags transitive SSOT violation where downstream module recalculates upstream data."""
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()
    diff_text = (
        "diff --git a/harness/presentation/reporter.py b/harness/presentation/reporter.py\n"
        "--- a/harness/presentation/reporter.py\n"
        "+++ b/harness/presentation/reporter.py\n"
        "@@ -20,3 +20,7 @@\n"
        " def format_report(module_ctx):\n"
        "+    # 违背 SSOT：下游重复计算上游已有 AST token 行数\n"
        "+    raw_lines = len(open(module_ctx.file_path).readlines())\n"
        "+    return f'Total lines: {raw_lines}'\n"
    )
    report = engine.adjudicate("下游表现层重复计算底层指标", diff_text)
    assert report.verdict in (Verdict.HOLD, Verdict.REJECT_REFACTOR)


def test_t2_f3_bva_multiline_legacy_dual_track(
    harness_api: Any,
) -> None:
    """F3.BVA.5: Rejects multi-file legacy dual-track split across separate package paths."""
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()
    diff_text = (
        "diff --git a/harness/v2/new_service.py b/harness/v2/new_service.py\n"
        "new file mode 100644\n"
        "--- /dev/null\n"
        "+++ b/harness/v2/new_service.py\n"
        "@@ -0,0 +1,5 @@\n"
        "+class NewService:\n"
        "+    def process(self): return 'v2'\n"
        "diff --git a/harness/router.py b/harness/router.py\n"
        "--- a/harness/router.py\n"
        "+++ b/harness/router.py\n"
        "@@ -10,2 +10,6 @@\n"
        "+def get_service(use_v2=False):\n"
        "+    if use_v2: return NewService()\n"
        "+    return harness.v1.old_service.OldService()\n"
    )
    report = engine.adjudicate("多文件引入新服务但保留旧版双轨分发", diff_text)
    assert report.verdict == Verdict.REJECT_REFACTOR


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
        working_dir="/home/square",
        modified_files=(),
        history_commands=(),
    )
    res_0 = interceptor.intercept(ctx_0.command, ctx_0)
    assert res_0.status in (GateStatus.ALLOW, GateStatus.FAST_PATH)

    ctx_1 = ExecutionContext(
        command="pytest tests/unit/test_fsm.py",
        working_dir="/home/square",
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
        working_dir="/home/square",
        modified_files=(),
        history_commands=("pytest tests/unit/test_fsm.py -v",),
    )
    res = interceptor.intercept(ctx.command, ctx)
    assert res.status == GateStatus.INTERCEPT_WITH_QUESTION
    assert res.motivation == BadMotivationType.SUNK_COST


def test_t2_f4_bva_fsm_state_count_threshold(
    harness_api: Any,
) -> None:
    """F4.BVA.3: Adjudication blade 4 rejects overcomplicated state machine exceeding 15 states."""
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()
    transitions = "\n".join(
        f"+        'STATE_{i}': 'STATE_{i + 1}'," for i in range(16)
    )
    diff_text = (
        "diff --git a/core/fsm.py b/core/fsm.py\n"
        "--- a/core/fsm.py\n"
        "+++ b/core/fsm.py\n"
        "@@ -1,5 +1,22 @@\n"
        "+class ComplexStateMachine:\n"
        "+    TRANSITIONS = {\n"
        f"{transitions}\n"
        "+    }\n"
    )
    report = engine.adjudicate("定义包含 16 个状态的复杂状态机", diff_text)
    assert report.verdict in (Verdict.HOLD, Verdict.REJECT_REFACTOR)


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
        working_dir="/home/square",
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
        working_dir="/home/square",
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
        working_dir="/home/square",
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
        working_dir="/home/square",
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
    """F5.BVA.4: Intercepts unprompted file re-read immediately following a passing targeted test."""
    interceptor_cls = harness_api.command_interceptor_cls
    interceptor = interceptor_cls()
    ctx = ExecutionContext(
        command="cat harness/config/loader.py",
        working_dir="/home/square",
        modified_files=(),
        history_commands=("pytest tests/unit/test_config.py",),
    )
    res = interceptor.intercept(ctx.command, ctx)
    assert res.status in (GateStatus.INTERCEPT_WITH_QUESTION, GateStatus.BLOCK)


def test_t2_f5_bva_boundary_between_real_and_hypothetical() -> None:
    """F5.BVA.5: Clarifies real blocker vs hypothetical risk in cognitive scaffolding spec."""
    spec_path = Path("/home/square/specs/cognitive_scaffolding.md")
    assert spec_path.is_file(), "specs/cognitive_scaffolding.md must exist"
    content = spec_path.read_text(encoding="utf-8")
    assert "真实阻塞" in content or "物理直觉" in content or "阻断" in content
    assert (
        "虚构" in content
        or "臆想" in content
        or "假设性" in content
        or "防御" in content
    )

# -*- coding: utf-8 -*-
"""Tier 1: Cognitive Scaffolding Base Feature Tests (F1 ~ F5).

This module implements category-partition feature coverage tests for:
- F1: Core Rigor Criterion (5 tests)
- F2: Domain Ontology & Abstraction (5 tests)
- F3: Value Closure & Evolution (5 tests)
- F4: First-Principles & Stop-Loss (5 tests)
- F5: Minimal Verification & Answer-and-Stop (5 tests)

Total: Exactly 25 tests.
"""

from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Any, Dict

from harness.foundation.exceptions import (
    ConfigurationError,
    HarnessError,
)
from harness.foundation.types import (
    BadMotivationType,
    BladeType,
    ExecutionContext,
    GateStatus,
    Verdict,
)


# ===========================================================================
# Feature 1: Core Rigor Criterion (F1, 5 Tests)
# ===========================================================================


def test_t1_f1_core_rigor_rejects_hash_obsession(
    harness_api: Any,
    assertions: Any,
) -> None:
    """F1.1: Intercepts repetitive performative file hashing without modifications."""
    interceptor_cls = harness_api.command_interceptor_cls
    interceptor = interceptor_cls()
    ctx = ExecutionContext(
        command="sha256sum harness/foundation/types.py",
        working_dir="/home/square",
        modified_files=(),
        history_commands=("git status",),
    )
    res = interceptor.intercept(ctx.command, ctx)
    assert res.status == GateStatus.INTERCEPT_WITH_QUESTION
    assert res.motivation == BadMotivationType.DEFENSIVE_ANXIETY
    assertions.assert_command_interception(
        res.status, res.question, "INTERCEPT_WITH_QUESTION", "决策"
    )


def test_t1_f1_core_rigor_approves_focused_execution(
    harness_api: Any,
) -> None:
    """F1.2: Approves focused, single-target test executions directly."""
    interceptor_cls = harness_api.command_interceptor_cls
    interceptor = interceptor_cls()
    ctx = ExecutionContext(
        command="pytest tests/unit/test_config.py -k test_empty_yaml",
        working_dir="/home/square",
        modified_files=("harness/config/loader.py",),
        history_commands=(),
    )
    res = interceptor.intercept(ctx.command, ctx)
    assert res.status in (GateStatus.ALLOW, GateStatus.FAST_PATH)
    assert res.question is None


def test_t1_f1_core_rigor_cognitive_spec_mapping() -> None:
    """F1.3: Cognitive scaffolding spec maps DEFENSIVE_ANXIETY to positive/negative criteria."""
    spec_path = Path("/home/square/specs/cognitive_scaffolding.md")
    assert spec_path.is_file(), "specs/cognitive_scaffolding.md must exist"
    content = spec_path.read_text(encoding="utf-8")

    # Positive essence criteria
    assert "核心逻辑切中本质" in content
    assert "目标场景真正跑通" in content
    assert "关键证据准确对位" in content

    # Negative performance vanity criteria
    assert "检查文件的次数" in content
    assert "盲目跑测的用例规模" in content
    assert "防御代码的厚度" in content

    # Motivation table entry
    assert "DEFENSIVE_ANXIETY" in content


def test_t1_f1_core_rigor_pr_evidence_priority(
    sample_spec_snippets: Dict[str, str],
) -> None:
    """F1.4: PR contract enforces direct scenario evidence over sheer test quantity."""
    pr_text = sample_spec_snippets["pr_contract_valid"]
    assert "## 2. 核心业务结果前后对比" in pr_text
    assert "空 YAML" in pr_text
    assert "兄弟场景: 空 JSON" in pr_text

    pr_spec = Path("/home/square/specs/pr_contract.md").read_text(encoding="utf-8")
    assert (
        "测试数字注水" in pr_spec
        or "严禁堆砌测试计数" in pr_spec
        or "充门面" in pr_spec
    )


def test_t1_f1_core_rigor_no_performance_overhead(
    harness_api: Any,
    assertions: Any,
) -> None:
    """F1.5: Dynamic perception and fast-path checking operate within < 10ms SLA."""
    interceptor_cls = harness_api.command_interceptor_cls
    interceptor = interceptor_cls()

    start = time.perf_counter()
    iterations = 50
    for _ in range(iterations):
        res = interceptor.is_fast_path(["README.md", "docs/architecture.md"])
        assert res is True
    elapsed_ms = ((time.perf_counter() - start) / iterations) * 1000.0

    assertions.assert_fast_path("FAST_PATH", elapsed_ms, max_allowed_ms=10.0)


# ===========================================================================
# Feature 2: Domain Ontology & Abstraction (F2, 5 Tests)
# ===========================================================================


def test_t1_f2_detects_sample_hardcoded_branch(
    harness_api: Any,
    sample_diff_snippets: Dict[str, str],
) -> None:
    """F2.1: Detects and flags localized hardcoding tailored to trigger sample."""
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()
    report = engine.adjudicate(
        task_spec="统一修复输入数据解析异常",
        pr_diff=sample_diff_snippets["bad_motivation_shortcircuit"],
    )
    abstraction_blades = [
        b
        for b in report.blade_evaluations
        if b.blade == BladeType.ABSTRACTION_GRANULARITY
    ]
    assert len(abstraction_blades) == 1
    assert abstraction_blades[0].passed is False


def test_t1_f2_adjudication_rejects_case_patch(
    harness_api: Any,
    assertions: Any,
    sample_diff_snippets: Dict[str, str],
) -> None:
    """F2.2: Adjudication issues REJECT_REFACTOR when PR applies a sample patch."""
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()
    report = engine.adjudicate(
        task_spec="统一修复输入数据解析异常",
        pr_diff=sample_diff_snippets["bad_motivation_shortcircuit"],
    )
    assert report.verdict == Verdict.REJECT_REFACTOR
    assertions.assert_inverted_pyramid(report.markdown_output)


def test_t1_f2_concept_attribution_questions() -> None:
    """F2.3: Cognitive scaffolding codifies Concept Attribution Three Questions."""
    content = Path("/home/square/specs/cognitive_scaffolding.md").read_text(
        encoding="utf-8"
    )
    assert "第一问（本质概念层级）" in content
    assert "第二问（同级兄弟场景全集）" in content
    assert "第三问（普适生效验证）" in content
    assert "严禁样本特判" in content
    assert "严禁把个体写成类" in content


def test_t1_f2_issue_contract_enforces_abstract_title() -> None:
    """F2.4: Issue contract rejects sample-anchored title and accepts domain-abstract title."""
    pattern = r"^\[(Bug|Refactor|Feat|Perf)\]\[[a-zA-Z0-9_\-/]+\]\s*.+$"
    bad_sample_title = "3_后手直拳报告里前手肘角判法不对，而且重复报10条次数不符"
    good_abstract_title = "[Bug][rules] 直拳肘角判定标准未统一"

    assert not (re.match(pattern, bad_sample_title) and len(bad_sample_title) <= 35)
    assert re.match(pattern, good_abstract_title) and len(good_abstract_title) <= 35


def test_t1_f2_pr_contract_requires_sibling_scenarios(
    sample_spec_snippets: Dict[str, str],
) -> None:
    """F2.5: PR contract mandates coverage for sibling scenarios alongside trigger sample."""
    pr_text = sample_spec_snippets["pr_contract_valid"]
    assert "兄弟场景" in pr_text
    assert "已接通的同级场景" in pr_text


# ===========================================================================
# Feature 3: Value Closure & Evolution (F3, 5 Tests)
# ===========================================================================


def test_t1_f3_detects_legacy_dual_track_branch(
    harness_api: Any,
    sample_diff_snippets: Dict[str, str],
) -> None:
    """F3.1: Flags cowardice branches such as use_legacy=True in PR diff."""
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()
    report = engine.adjudicate(
        task_spec="重构计算模块统一算法",
        pr_diff=sample_diff_snippets["bad_motivation_legacy_dual_track"],
    )
    assert report.verdict == Verdict.REJECT_REFACTOR
    evolution_blades = [
        b
        for b in report.blade_evaluations
        if b.blade == BladeType.EVOLUTION_THOROUGHNESS
    ]
    assert len(evolution_blades) == 1
    assert evolution_blades[0].passed is False


def test_t1_f3_pr_contract_integrity_red_line(
    sample_spec_snippets: Dict[str, str],
) -> None:
    """F3.2: PR contract strictly enforces the integrity red line row."""
    valid_pr = sample_spec_snippets["pr_contract_valid"]
    assert "保留差异 / 未覆盖项" in valid_pr

    pr_spec = Path("/home/square/specs/pr_contract.md").read_text(encoding="utf-8")
    assert "保留差异 / 未覆盖项" in pr_spec
    assert "诚信红线" in pr_spec or "严禁隐藏已知未覆盖场景" in pr_spec


def test_t1_f3_ssot_enforcement() -> None:
    """F3.3: Cognitive scaffolding codifies Single Source of Truth (SSOT) iron rule."""
    content = Path("/home/square/specs/cognitive_scaffolding.md").read_text(
        encoding="utf-8"
    )
    assert "单一事实来源" in content
    assert "SSOT" in content
    assert "严禁在多个模块中重复计算同源数据" in content


def test_t1_f3_fail_explainable_retention() -> None:
    """F3.4: Fail-fast domain exceptions retain explanation context and key details."""
    err = ConfigurationError(
        "Invalid budget ceiling",
        path="config.yaml",
        key="rules.max_module_lines",
        details={"provided": -10, "min_allowed": 1},
    )
    assert err.path == "config.yaml"
    assert err.key == "rules.max_module_lines"
    assert err.details["provided"] == -10
    assert "Invalid budget ceiling" in str(err)
    assert issubclass(ConfigurationError, HarnessError)


def test_t1_f3_adjudication_flags_half_baked_refactoring(
    harness_api: Any,
) -> None:
    """F3.5: Flags half-baked refactoring that introduces new code without migrating consumers."""
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()
    half_baked_diff = (
        "diff --git a/harness/rules/new_rule.py b/harness/rules/new_rule.py\n"
        "new file mode 100644\n"
        "--- /dev/null\n"
        "+++ b/harness/rules/new_rule.py\n"
        "@@ -0,0 +1,5 @@\n"
        "+class NewRuleEngine:\n"
        "+    def evaluate(self): pass\n"
    )
    report = engine.adjudicate(
        task_spec="全量替换 OldRuleEngine 并迁移调用方",
        pr_diff=half_baked_diff,
    )
    evolution_blades = [
        b
        for b in report.blade_evaluations
        if b.blade == BladeType.EVOLUTION_THOROUGHNESS
    ]
    assert len(evolution_blades) == 1
    assert evolution_blades[0].passed is False


# ===========================================================================
# Feature 4: First-Principles & Stop-Loss (F4, 5 Tests)
# ===========================================================================


def test_t1_f4_detects_one_round_blocked_deadlock(
    harness_api: Any,
) -> None:
    """F4.1: Perception detects repeated identical failing attempts and flags SUNK_COST."""
    interceptor_cls = harness_api.command_interceptor_cls
    interceptor = interceptor_cls()
    ctx = ExecutionContext(
        command="pytest tests/unit/test_fsm.py",
        working_dir="/home/square",
        modified_files=(),
        history_commands=("pytest tests/unit/test_fsm.py",),
    )
    res = interceptor.intercept(ctx.command, ctx)
    assert res.status == GateStatus.INTERCEPT_WITH_QUESTION
    assert res.motivation == BadMotivationType.SUNK_COST


def test_t1_f4_stop_loss_circuit_breaker_prompt(
    harness_api: Any,
) -> None:
    """F4.2: Stop-loss circuit breaker prompts halting, minimal counterexample, and reflection."""
    interceptor_cls = harness_api.command_interceptor_cls
    interceptor = interceptor_cls()
    ctx = ExecutionContext(
        command="python brute_force_solver.py",
        working_dir="/home/square",
        modified_files=(),
        history_commands=("python brute_force_solver.py",),
    )
    res = interceptor.intercept(ctx.command, ctx)
    assert res.question is not None
    has_stop_loss_keyword = any(
        kw in res.question for kw in ("熔断", "反例", "停手", "决策", "核心")
    )
    assert has_stop_loss_keyword, f"Question missing expected keyword: {res.question}"


def test_t1_f4_adjudication_flags_overcomplicated_fsm(
    harness_api: Any,
) -> None:
    """F4.3: Blade COMPLEXITY_ROI flags overcomplicated state machines for simple logic."""
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()
    overengineered_diff = (
        "diff --git a/harness/fsm.py b/harness/fsm.py\n"
        "new file mode 100644\n"
        "--- /dev/null\n"
        "+++ b/harness/fsm.py\n"
        "@@ -0,0 +1,25 @@\n"
        "+class ComplexHierarchicalFSM:\n"
        "+    def transition_alpha_to_beta(self): pass\n"
        "+    def transition_beta_to_gamma(self): pass\n"
        "+    def transition_gamma_to_delta(self): pass\n"
    )
    report = engine.adjudicate(
        task_spec="仅需二元开关标志的简单场景",
        pr_diff=overengineered_diff,
    )
    complexity_blades = [
        b for b in report.blade_evaluations if b.blade == BladeType.COMPLEXITY_ROI
    ]
    assert len(complexity_blades) == 1
    assert complexity_blades[0].passed is False


def test_t1_f4_cognitive_spec_physical_commonsense() -> None:
    """F4.4: Scaffolding mandates physical commonsense intuition and Occam's razor."""
    content = Path("/home/square/specs/cognitive_scaffolding.md").read_text(
        encoding="utf-8"
    )
    assert "第一性原理" in content
    assert "物理常识优先" in content
    assert "专业人类肉眼检验法" in content
    assert "奥卡姆剃刀" in content


def test_t1_f4_minimal_counterexample_reporting() -> None:
    """F4.5: Stop-loss reporting format requires minimal runnable counterexample scripts."""
    issue_spec = Path("/home/square/specs/issue_contract.md").read_text(
        encoding="utf-8"
    )
    review_spec = Path("/home/square/specs/review_contract.md").read_text(
        encoding="utf-8"
    )
    assert "最小可运行复现" in issue_spec or "最小复现" in issue_spec
    assert "反例" in review_spec or "反例" in issue_spec


# ===========================================================================
# Feature 5: Minimal Verification & Answer-and-Stop (F5, 5 Tests)
# ===========================================================================


def test_t1_f5_four_element_admission_validation() -> None:
    """F5.1: Cognitive scaffolding enforces 4 elements of inspection admission."""
    content = Path("/home/square/specs/cognitive_scaffolding.md").read_text(
        encoding="utf-8"
    )
    assert "待回答问题" in content
    assert "最小对象" in content
    assert "最小检查" in content
    assert "停止条件" in content


def test_t1_f5_intercepts_unprompted_final_sweep(
    harness_api: Any,
    assertions: Any,
) -> None:
    """F5.2: Intercepts unprompted full repository test run following a passed targeted test."""
    interceptor_cls = harness_api.command_interceptor_cls
    interceptor = interceptor_cls()
    ctx = ExecutionContext(
        command="pytest",
        working_dir="/home/square",
        modified_files=("harness/config/loader.py",),
        history_commands=("pytest tests/unit/test_config.py",),
    )
    res = interceptor.intercept(ctx.command, ctx)
    assert res.status == GateStatus.INTERCEPT_WITH_QUESTION
    assert res.motivation == BadMotivationType.DEFENSIVE_ANXIETY
    assertions.assert_command_interception(
        res.status, res.question, "INTERCEPT_WITH_QUESTION", "决策"
    )


def test_t1_f5_allows_minimal_target_test(
    harness_api: Any,
) -> None:
    """F5.3: Directly permits single-target minimal verification command."""
    interceptor_cls = harness_api.command_interceptor_cls
    interceptor = interceptor_cls()
    ctx = ExecutionContext(
        command="pytest tests/unit/test_config.py -k test_default_harness_and_rules",
        working_dir="/home/square",
        modified_files=("harness/config/loader.py",),
        history_commands=(),
    )
    res = interceptor.intercept(ctx.command, ctx)
    assert res.status in (GateStatus.ALLOW, GateStatus.FAST_PATH)


def test_t1_f5_default_trust_existing_state(
    harness_api: Any,
) -> None:
    """F5.4: Intercepts repetitive status checks when working state is already verified."""
    interceptor_cls = harness_api.command_interceptor_cls
    interceptor = interceptor_cls()
    ctx = ExecutionContext(
        command="git status",
        working_dir="/home/square",
        modified_files=(),
        history_commands=("git status",),
    )
    res = interceptor.intercept(ctx.command, ctx)
    assert res.status == GateStatus.INTERCEPT_WITH_QUESTION
    assert res.question is not None


def test_t1_f5_distinguishes_real_block_vs_theoretical() -> None:
    """F5.5: Scaffolding explicitly separates real blockers from theoretical possibilities."""
    content = Path("/home/square/specs/cognitive_scaffolding.md").read_text(
        encoding="utf-8"
    )
    assert "区分真实阻塞与理论可能" in content
    assert "只有确定导致程序无法运行的缺陷才是" in content or "真实阻塞" in content
    assert "严禁拿理论可能当借口暂停推进" in content or "理论可能" in content

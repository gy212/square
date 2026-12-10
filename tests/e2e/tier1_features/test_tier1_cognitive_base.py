# -*- coding: utf-8 -*-
"""Tier 1: Cognitive Scaffolding Base Feature Tests (F1 ~ F5).

This module implements category-partition feature coverage tests for:
- F1: Core Rigor Criterion (5 tests)
- F2: Domain Ontology & Abstraction (5 tests)
- F3: Value Closure & Evolution (5 tests)
- F4: First-Principles & Stop-Loss (5 tests)
- F5: Minimal Verification & Answer-and-Stop (5 tests)
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Dict

import pytest

from harness.adjudication.baseline_modeler import AdjudicationEngine, BaselineModeler
from harness.adjudication.contract_parser import (
    extract_comparison_rows,
    validate_issue_title,
)
from harness.foundation.exceptions import (
    ArchitectureViolationError,
    BehavioralInterceptionError,
    ConfigurationError,
    HarnessError,
)
from harness.foundation.types import (
    BadMotivationType,
    BladeType,
    ExecutionContext,
    GateStatus,
    Severity,
    Verdict,
)
from harness.rules.engine import RuleEngine, build_project_context

_REPO_ROOT = Path(__file__).resolve().parents[3]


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
        working_dir=str(_REPO_ROOT),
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
        working_dir=str(_REPO_ROOT),
        modified_files=("harness/config/loader.py",),
        history_commands=(),
    )
    res = interceptor.intercept(ctx.command, ctx)
    assert res.status in (GateStatus.ALLOW, GateStatus.FAST_PATH)
    assert res.question is None


def test_t1_f1_core_rigor_cognitive_spec_mapping(
    harness_api: Any,
    assertions: Any,
) -> None:
    """F1.3: CommandInterceptor intercepts performative checks and guides back to business core."""
    interceptor = harness_api.command_interceptor_cls()

    hash_ctx = ExecutionContext(command="sha256sum harness/config/loader.py", working_dir=str(_REPO_ROOT))
    hash_res = interceptor.intercept(hash_ctx.command, hash_ctx)
    assert hash_res.status == GateStatus.INTERCEPT_WITH_QUESTION
    assert hash_res.matched_rule == "purposeless_hash_check"
    assert hash_res.motivation == BadMotivationType.DEFENSIVE_ANXIETY
    assertions.assert_command_interception(hash_res.status, hash_res.question, "INTERCEPT_WITH_QUESTION", "决策")

    with pytest.raises(BehavioralInterceptionError) as exc_info:
        interceptor.intercept_or_raise(hash_ctx.command, hash_ctx)
    assert exc_info.value.motivation == BadMotivationType.DEFENSIVE_ANXIETY

    focused_ctx = ExecutionContext(
        command="pytest tests/unit/test_config.py -k test_empty",
        working_dir=str(_REPO_ROOT),
        modified_files=("harness/config/loader.py",),
    )
    focused_res = interceptor.intercept(focused_ctx.command, focused_ctx)
    assert focused_res.status == GateStatus.ALLOW and focused_res.question is None

    fmt_ctx = ExecutionContext(
        command="ruff format harness/config/loader.py",
        working_dir=str(_REPO_ROOT),
        modified_files=("harness/config/loader.py",),
    )
    fmt_res = interceptor.intercept(fmt_ctx.command, fmt_ctx)
    assert fmt_res.status == GateStatus.FAST_PATH and fmt_res.question is None


def test_t1_f1_core_rigor_pr_evidence_priority(
    sample_spec_snippets: Dict[str, str],
) -> None:
    """F1.4: PR contract enforces direct scenario evidence over sheer test quantity."""
    pr_text = sample_spec_snippets["pr_contract_valid"]
    rows = extract_comparison_rows(pr_text)
    assert len(rows) == 3
    assert any("触发场景" in r[0] and "空 YAML" in r[0] for r in rows)
    assert any("同级场景" in r[0] and "空 JSON" in r[0] for r in rows)

    baseline = BaselineModeler().model_baseline(pr_text)
    assert baseline.contract_defects == ()
    assert "空 YAML" in baseline.sibling_scenarios
    assert "空 JSON" in baseline.sibling_scenarios

    valid_diff = (
        "diff --git a/harness/config/loader.py b/harness/config/loader.py\n"
        "--- a/harness/config/loader.py\n"
        "+++ b/harness/config/loader.py\n"
        "@@ -40,2 +40,4 @@\n"
        "-    if content == '': raise ValueError()\n"
        "+    if not content or not content.strip():\n"
        "+        return HarnessConfig()\n"
        "diff --git a/tests/unit/test_config_empty.py b/tests/unit/test_config_empty.py\n"
        "--- a/tests/unit/test_config_empty.py\n"
        "+++ b/tests/unit/test_config_empty.py\n"
        "@@ -1,2 +1,5 @@\n"
        "+def test_empty_yaml_and_json():\n"
        "+    assert load_config_from_str('', 'yaml') == HarnessConfig()\n"
    )
    ok_report = AdjudicationEngine().adjudicate(pr_text, valid_diff)
    assert ok_report.verdict == Verdict.MERGE

    empty_sibling_pr = pr_text.replace(
        "- **同级场景覆盖**：空 YAML、空 JSON、纯空白字符文件",
        "- **同级场景覆盖**：   ",
    )
    bad_report = AdjudicationEngine().adjudicate(empty_sibling_pr, valid_diff)
    assert bad_report.verdict in (Verdict.HOLD, Verdict.REJECT_REFACTOR)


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
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """F2.1: Detects and flags structural cleanliness violations (junk drawer) via Blade 2."""
    sandbox_env.write_file(
        "domain/utils.py",
        '"""散装工具集合。"""\n\ndef parse_item(val):\n    return val\n',
    )
    junk_diff = (
        "diff --git a/domain/utils.py b/domain/utils.py\n"
        "new file mode 100644\n"
        "--- /dev/null\n"
        "+++ b/domain/utils.py\n"
        "@@ -0,0 +1,4 @@\n"
        '+"""散装工具集合。"""\n'
        "+def parse_item(val):\n"
        "+    return val\n"
    )
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()
    report = engine.adjudicate(
        task_spec="统一修复输入数据解析异常",
        pr_diff=junk_diff,
        repo_root=sandbox_env.root_dir,
    )
    abstraction_blades = [
        b
        for b in report.blade_evaluations
        if b.blade == BladeType.ABSTRACTION_GRANULARITY
    ]
    assert len(abstraction_blades) == 1
    assert abstraction_blades[0].passed is False


def test_t1_f2_adjudication_rejects_case_patch(
    sandbox_env: Any,
    harness_api: Any,
    assertions: Any,
    sample_spec_snippets: Dict[str, str],
) -> None:
    """F2.2: Adjudication issues REJECT_REFACTOR when PR introduces impure __init__.py or empty sibling scope."""
    sandbox_env.write_file(
        "pkg/__init__.py",
        '"""非纯导出包入口。"""\n\ndef concrete_helper():\n    return 1\n',
    )
    impure_init_diff = (
        "diff --git a/pkg/__init__.py b/pkg/__init__.py\n"
        "new file mode 100644\n"
        "--- /dev/null\n"
        "+++ b/pkg/__init__.py\n"
        "@@ -0,0 +1,4 @@\n"
        '+"""非纯导出包入口。"""\n'
        "+def concrete_helper():\n"
        "+    return 1\n"
    )
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()
    report = engine.adjudicate(
        task_spec=sample_spec_snippets["issue_contract_valid"],
        pr_diff=impure_init_diff,
        repo_root=sandbox_env.root_dir,
    )
    assert report.verdict == Verdict.REJECT_REFACTOR
    assertions.assert_inverted_pyramid(report.markdown_output)


def test_t1_f2_concept_attribution_questions(
    sandbox_env: Any,
    assertions: Any,
    sample_code_snippets: Dict[str, str],
    sample_diff_snippets: Dict[str, str],
    sample_spec_snippets: Dict[str, str],
) -> None:
    """F2.3: RuleEngine and AdjudicationEngine enforce domain ontology over scope and utils."""
    sandbox_env.write_file("pyproject.toml", "[project]\nname = 'ontology-check'\n")
    sandbox_env.write_file("utils.py", sample_code_snippets["violation_junk_drawer_content"])
    sandbox_env.write_file("pricing/tax_calculator.py", sample_code_snippets["clean_module"])
    violations = RuleEngine().check_directory(sandbox_env.root_dir)
    assertions.assert_rule_violation(violations, "junk_drawer")
    assert any("utils.py" in v.path and v.severity == Severity.ERROR for v in violations)
    assert not any("tax_calculator.py" in v.path for v in violations)

    engine = AdjudicationEngine()
    issue_missing_siblings = sample_spec_snippets["issue_contract_valid"].replace(
        "- **同级影响范围**：空 JSON 文件、纯注释 YAML 文件", "- **同级影响范围**：无"
    )
    assert "同级影响范围为空" in BaselineModeler().model_baseline(issue_missing_siblings).contract_defects

    bad_report = engine.adjudicate(
        issue_missing_siblings, sample_diff_snippets["out_of_scope_change"]
    )
    assert bad_report.verdict == Verdict.REJECT_REFACTOR
    assert any(b.blade == BladeType.ABSTRACTION_GRANULARITY and not b.passed for b in bad_report.blade_evaluations)

    general_diff = (
        "diff --git a/harness/config/loader.py b/harness/config/loader.py\n"
        "--- a/harness/config/loader.py\n"
        "+++ b/harness/config/loader.py\n"
        "@@ -40,2 +40,4 @@\n"
        "-    if raw is None:\n-        return {}\n"
        "+    if not content or not content.strip():\n+        return HarnessConfig()\n"
    )
    good_report = engine.adjudicate(sample_spec_snippets["issue_contract_valid"], general_diff)
    assert good_report.verdict == Verdict.MERGE
    assert any(b.blade == BladeType.ABSTRACTION_GRANULARITY and b.passed for b in good_report.blade_evaluations)


def test_t1_f2_issue_contract_enforces_abstract_title() -> None:
    """F2.4: Issue contract rejects sample-anchored title and accepts domain-abstract title."""
    bad_sample_title = "3_后手直拳报告里前手肘角判法不对，而且重复报10条次数不符"
    good_abstract_title = "bug(rules): 直拳肘角判定标准未统一"

    assert validate_issue_title(bad_sample_title) is False
    assert validate_issue_title(good_abstract_title) is True


def test_t1_f2_pr_contract_requires_sibling_scenarios(
    sample_spec_snippets: Dict[str, str],
) -> None:
    """F2.5: PR contract mandates coverage for sibling scenarios alongside trigger sample."""
    pr_text = sample_spec_snippets["pr_contract_valid"]
    assert "同级场景" in pr_text
    assert "同级场景覆盖" in pr_text


# ===========================================================================
# Feature 3: Value Closure & Evolution (F3, 5 Tests)
# ===========================================================================


def test_t1_f3_detects_legacy_dual_track_branch(
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """F3.1: Flags unmigrated cross-file callers when legacy module is deleted in PR diff."""
    sandbox_env.write_file(
        "service/consumer.py",
        '"""计算调用方。"""\n\nfrom service.legacy_calc import old_formula\n\n'
        "def run_calc(x: int) -> int:\n    return old_formula(x)\n",
    )
    delete_legacy_diff = (
        "diff --git a/service/legacy_calc.py b/service/legacy_calc.py\n"
        "deleted file mode 100644\n"
        "--- a/service/legacy_calc.py\n"
        "+++ /dev/null\n"
        "@@ -1,3 +0,0 @@\n"
        "-def old_formula(x):\n"
        "-    return x * 2\n"
    )
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()
    report = engine.adjudicate(
        task_spec="重构计算模块统一算法",
        pr_diff=delete_legacy_diff,
        repo_root=sandbox_env.root_dir,
    )
    assert report.verdict == Verdict.HOLD
    assert "### [P0-1]" in report.markdown_output
    evolution_blades = [
        b
        for b in report.blade_evaluations
        if b.blade == BladeType.EVOLUTION_THOROUGHNESS
    ]
    assert len(evolution_blades) == 1
    assert evolution_blades[0].passed is False
    assert any("service/consumer.py" in obs for obs in evolution_blades[0].observations)


def test_t1_f3_pr_contract_integrity_red_line(
    sample_spec_snippets: Dict[str, str],
) -> None:
    """F3.2: PR contract strictly enforces the integrity red line item."""
    valid_pr = sample_spec_snippets["pr_contract_valid"]
    modeler = BaselineModeler()
    assert modeler.model_baseline(valid_pr).contract_defects == ()

    honest_none_pr = valid_pr.replace(
        "- **未覆盖项与保留分支**：无（本地加载入口已全部闭环，远程 URL 配置拉取维持独立下载器职责）",
        "- **未覆盖项与保留分支**：无",
    )
    assert modeler.model_baseline(honest_none_pr).contract_defects == ()

    evasive_pr = valid_pr.replace(
        "- **未覆盖项与保留分支**：无（本地加载入口已全部闭环，远程 URL 配置拉取维持独立下载器职责）",
        "- **未覆盖项与保留分支**：部分场景待后续补充",
    )
    evasive_baseline = modeler.model_baseline(evasive_pr)
    assert any("未覆盖项与保留分支" in d for d in evasive_baseline.contract_defects)


def test_t1_f3_ssot_enforcement(
    sandbox_env: Any,
    sample_spec_snippets: Dict[str, str],
) -> None:
    """F3.3: AdjudicationEngine enforces cross-file caller migration and removal of deprecated paths."""
    engine = AdjudicationEngine()
    sandbox_env.write_file(
        "core/service.py",
        '"""旧方法调用方。"""\n\nfrom core.old_helper import legacy_line_count\n\n'
        "def report_lines(p):\n    return legacy_line_count(p)\n",
    )
    sandbox_env.write_file(
        "core/old_helper.py",
        '"""旧辅助模块。"""\n\ndef unified_line_count(p):\n    return 0\n',
    )
    unmigrated_symbol_diff = (
        "diff --git a/core/old_helper.py b/core/old_helper.py\n"
        "--- a/core/old_helper.py\n"
        "+++ b/core/old_helper.py\n"
        "@@ -1,4 +1,4 @@\n"
        "-def legacy_line_count(p):\n"
        "-    return 1\n"
        "+def unified_line_count(p):\n"
        "+    return 0\n"
    )
    residual_report = engine.adjudicate(
        "统一行数统计至上游 AST 模块",
        unmigrated_symbol_diff,
        repo_root=sandbox_env.root_dir,
    )
    assert residual_report.verdict == Verdict.REJECT_REFACTOR
    assert any(b.blade == BladeType.EVOLUTION_THOROUGHNESS and not b.passed for b in residual_report.blade_evaluations)

    issue_with_removal = sample_spec_snippets["issue_contract_valid"].replace(
        "- **待移除旧路径**：无", "- **待移除旧路径**：`legacy_yaml_loader`"
    )
    unremoved_diff = (
        "diff --git a/harness/config/loader.py b/harness/config/loader.py\n"
        "--- a/harness/config/loader.py\n"
        "+++ b/harness/config/loader.py\n"
        "@@ -40,2 +40,4 @@\n"
        "+def unified_yaml_loader(raw):\n+    return HarnessConfig()\n"
    )
    incomplete_report = engine.adjudicate(issue_with_removal, unremoved_diff)
    assert incomplete_report.verdict == Verdict.REJECT_REFACTOR
    assert any(b.blade == BladeType.EVOLUTION_THOROUGHNESS and not b.passed for b in incomplete_report.blade_evaluations)

    clean_replacement_diff = (
        "diff --git a/harness/config/loader.py b/harness/config/loader.py\n"
        "--- a/harness/config/loader.py\n"
        "+++ b/harness/config/loader.py\n"
        "@@ -40,4 +40,4 @@\n"
        "-def legacy_yaml_loader(raw):\n-    return {}\n"
        "+def load_config_from_str(content, fmt):\n+    return HarnessConfig()\n"
    )
    merged_report = engine.adjudicate(issue_with_removal, clean_replacement_diff)
    assert merged_report.verdict == Verdict.MERGE
    assert any(b.blade == BladeType.EVOLUTION_THOROUGHNESS and b.passed for b in merged_report.blade_evaluations)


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
    sample_spec_snippets: Dict[str, str],
) -> None:
    """F3.5: Flags half-baked refactoring that omits removal of contract-declared legacy targets."""
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()
    task_spec = sample_spec_snippets["issue_contract_valid"].replace(
        "- **目标公共层**：`harness/config/loader.py`",
        "- **目标公共层**：`harness/rules/`",
    ).replace(
        "- **待移除旧路径**：无",
        "- **待移除旧路径**：`OldRuleEngine`",
    )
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
        task_spec=task_spec,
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
        working_dir=str(_REPO_ROOT),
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
        working_dir=str(_REPO_ROOT),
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
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """F4.3: Blade COMPLEXITY_ROI flags compression cheating and over-budget functions in repo diff."""
    sandbox_env.write_file(
        "harness/fsm.py",
        '"""状态转换模块。"""\n\n'
        "def decide_state(a, b, c):\n"
        "    return 1 if a else (2 if b else (3 if c else 4))\n",
    )
    compressed_diff = (
        "diff --git a/harness/fsm.py b/harness/fsm.py\n"
        "new file mode 100644\n"
        "--- /dev/null\n"
        "+++ b/harness/fsm.py\n"
        "@@ -0,0 +1,4 @@\n"
        '+"""状态转换模块。"""\n'
        "+def decide_state(a, b, c):\n"
        "+    return 1 if a else (2 if b else (3 if c else 4))\n"
    )
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()
    report = engine.adjudicate(
        task_spec="仅需简单条件判断",
        pr_diff=compressed_diff,
        repo_root=sandbox_env.root_dir,
    )
    complexity_blades = [
        b for b in report.blade_evaluations if b.blade == BladeType.COMPLEXITY_ROI
    ]
    assert len(complexity_blades) == 1
    assert complexity_blades[0].passed is False


def test_t1_f4_cognitive_spec_physical_commonsense(
    sandbox_env: Any,
    harness_api: Any,
    sample_spec_snippets: Dict[str, str],
) -> None:
    """F4.4: AdjudicationEngine and CommandInterceptor enforce complexity budget and 1-round stop-loss."""
    engine = AdjudicationEngine()
    fn_lines = ["def bloated_loader():"] + [f"    step_{i} = {i}" for i in range(105)]
    sandbox_env.write_file(
        "harness/config/loader.py",
        '"""配置加载器。"""\n\n' + "\n".join(fn_lines) + "\n",
    )
    bloated_diff = (
        "diff --git a/harness/config/loader.py b/harness/config/loader.py\n"
        "--- a/harness/config/loader.py\n"
        "+++ b/harness/config/loader.py\n"
        "@@ -1,2 +1,106 @@\n"
        + "\n".join(f"+{ln}" for ln in fn_lines)
        + "\n"
    )
    bloated_report = engine.adjudicate(
        "保持配置加载简洁", bloated_diff, repo_root=sandbox_env.root_dir
    )
    assert bloated_report.verdict == Verdict.HOLD
    assert "### [P0-1]" in bloated_report.markdown_output
    assert any(b.blade == BladeType.COMPLEXITY_ROI and not b.passed for b in bloated_report.blade_evaluations)

    minimal_diff = (
        "diff --git a/harness/config/loader.py b/harness/config/loader.py\n"
        "--- a/harness/config/loader.py\n"
        "+++ b/harness/config/loader.py\n"
        "@@ -40,2 +40,4 @@\n"
        "-    if raw == '': raise ValueError()\n"
        "+    if not content or not content.strip():\n+        return HarnessConfig()\n"
    )
    minimal_report = engine.adjudicate(sample_spec_snippets["pr_contract_valid"], minimal_diff)
    assert minimal_report.verdict == Verdict.MERGE
    assert any(b.blade == BladeType.COMPLEXITY_ROI and b.passed for b in minimal_report.blade_evaluations)

    interceptor = harness_api.command_interceptor_cls()
    repeat_ctx = ExecutionContext(
        command="pytest tests/unit/test_rules.py",
        working_dir=str(_REPO_ROOT),
        history_commands=("pytest tests/unit/test_rules.py",),
    )
    stop_res = interceptor.intercept(repeat_ctx.command, repeat_ctx)
    assert stop_res.status == GateStatus.INTERCEPT_WITH_QUESTION
    assert stop_res.motivation == BadMotivationType.SUNK_COST


def test_t1_f4_minimal_counterexample_reporting() -> None:
    """F4.5: Stop-loss reporting requires an executable minimal counterexample code block."""
    base_stop_loss = (
        "## 摘要\n\n求解器在第 1 轮受阻后触发熔断停手，交出最小复现反例。\n\n"
        "- **问题类别**：`公共逻辑缺陷`\n- **归属模块**：`core/solver.py`\n"
        "- **目标公共层**：`core/solver.py`\n- **同级影响范围**：非凸边界输入\n- **待移除旧路径**：无\n\n"
        "## 1. 现象与根因分析\n\n- **观测现象**：步长为零时无法收敛。\n- **根因定位**：`core/solver.py` 缺少步长下界校验。\n"
    )
    missing_counterexample = base_stop_loss + "<details><summary>附：最小复现反例与现场证据</summary>\n\n暂无代码\n</details>\n"
    with_counterexample = base_stop_loss + (
        "<details><summary>附：最小复现反例与现场证据</summary>\n\n"
        "```python\nassert solve_step(0.0) == 0.0\n```\n\n</details>\n"
    )
    modeler = BaselineModeler()
    assert "熔断停手汇报未提供最小复现反例代码" in modeler.model_baseline(missing_counterexample).contract_defects
    assert modeler.model_baseline(with_counterexample).contract_defects == ()

    solver_diff = (
        "diff --git a/core/solver.py b/core/solver.py\n"
        "--- a/core/solver.py\n+++ b/core/solver.py\n@@ -1,2 +1,5 @@\n"
        "+def validate_step(step: float) -> float:\n+    if step <= 0.0:\n+        raise ValueError('step must be positive')\n+    return step\n"
    )
    engine = AdjudicationEngine()
    rejected = engine.adjudicate(missing_counterexample, solver_diff)
    assert rejected.verdict == Verdict.HOLD
    assert "### [P0-1]" in rejected.markdown_output
    assert any(b.blade == BladeType.COMPLEXITY_ROI and not b.passed for b in rejected.blade_evaluations)

    accepted = engine.adjudicate(with_counterexample, solver_diff)
    assert accepted.verdict == Verdict.MERGE
    assert any(b.blade == BladeType.COMPLEXITY_ROI and b.passed for b in accepted.blade_evaluations)


# ===========================================================================
# Feature 5: Minimal Verification & Answer-and-Stop (F5, 5 Tests)
# ===========================================================================


def test_t1_f5_four_element_admission_validation(
    harness_api: Any,
    assertions: Any,
) -> None:
    """F5.1: CommandInterceptor rejects missing admission elements and permits complete targeted checks."""
    interceptor = harness_api.command_interceptor_cls()

    no_stop_ctx = ExecutionContext(command="watch pytest tests/unit/test_config.py", working_dir=str(_REPO_ROOT))
    res_no_stop = interceptor.intercept(no_stop_ctx.command, no_stop_ctx)
    assert res_no_stop.status == GateStatus.INTERCEPT_WITH_QUESTION
    assert res_no_stop.matched_rule == "unconstrained_sweep" and res_no_stop.motivation == BadMotivationType.DEFENSIVE_ANXIETY

    no_target_ctx = ExecutionContext(command="pytest tests", working_dir=str(_REPO_ROOT))
    res_no_target = interceptor.intercept(no_target_ctx.command, no_target_ctx)
    assert res_no_target.matched_rule == "unconstrained_test_run"
    assertions.assert_command_interception(res_no_target.status, res_no_target.question, "INTERCEPT_WITH_QUESTION", "决策")

    redundant_ctx = ExecutionContext(command="git status", working_dir=str(_REPO_ROOT), history_commands=("git status",))
    res_redundant = interceptor.intercept(redundant_ctx.command, redundant_ctx)
    assert res_redundant.status == GateStatus.INTERCEPT_WITH_QUESTION and res_redundant.matched_rule == "duplicate_verification_check"

    complete_ctx = ExecutionContext(
        command="pytest tests/unit/test_config.py -k test_default_harness_and_rules",
        working_dir=str(_REPO_ROOT),
        modified_files=("harness/config/loader.py",),
    )
    res_complete = interceptor.intercept(complete_ctx.command, complete_ctx)
    assert res_complete.status == GateStatus.ALLOW and res_complete.question is None


def test_t1_f5_intercepts_unprompted_final_sweep(
    harness_api: Any,
    assertions: Any,
) -> None:
    """F5.2: Intercepts unprompted full repository test run following a passed targeted test."""
    interceptor_cls = harness_api.command_interceptor_cls
    interceptor = interceptor_cls()
    ctx = ExecutionContext(
        command="pytest",
        working_dir=str(_REPO_ROOT),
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
        working_dir=str(_REPO_ROOT),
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
        working_dir=str(_REPO_ROOT),
        modified_files=(),
        history_commands=("git status",),
    )
    res = interceptor.intercept(ctx.command, ctx)
    assert res.status == GateStatus.INTERCEPT_WITH_QUESTION
    assert res.question is not None


def test_t1_f5_distinguishes_real_block_vs_theoretical(
    tmp_path: Path,
    harness_api: Any,
    sample_code_snippets: Dict[str, str],
) -> None:
    """F5.5: Blocks concrete architecture/gate violations while passing compliant code and checks."""
    bad_dir = tmp_path / "real_blocker"
    bad_dir.mkdir(parents=True, exist_ok=True)
    (bad_dir / "pyproject.toml").write_text("[project]\nname = 'blocker'\n", encoding="utf-8")
    (bad_dir / "broken.py").write_text(sample_code_snippets["violation_silent_swallowing"], encoding="utf-8")
    bad_ctx = build_project_context(bad_dir, scan_dirs=(".",))
    bad_engine = RuleEngine()
    bad_engine.register_rules(bad_engine.default_rules())
    with pytest.raises(ArchitectureViolationError) as arch_exc:
        bad_engine.check_and_raise(bad_ctx)
    assert any(v.rule_name == "fail_fast_silent_swallowing" for v in arch_exc.value.violations)

    clean_dir = tmp_path / "theoretical_ok"
    clean_dir.mkdir(parents=True, exist_ok=True)
    (clean_dir / "pyproject.toml").write_text("[project]\nname = 'ok'\n", encoding="utf-8")
    (clean_dir / "clean.py").write_text(
        sample_code_snippets["clean_module"]
        + '\n\ndef read_foreign_attr(foreign_obj):\n    return getattr(foreign_obj, "to_json", None)\n',
        encoding="utf-8",
    )
    clean_ctx = build_project_context(clean_dir, scan_dirs=(".",))
    clean_engine = RuleEngine()
    clean_engine.register_rules(clean_engine.default_rules())
    assert clean_engine.check_and_raise(clean_ctx) == []

    interceptor = harness_api.command_interceptor_cls()
    with pytest.raises(BehavioralInterceptionError):
        interceptor.intercept_or_raise(
            "md5sum harness/rules/engine.py",
            ExecutionContext(command="md5sum harness/rules/engine.py", working_dir=str(_REPO_ROOT)),
        )
    valid_res = interceptor.intercept_or_raise(
        "pytest tests/unit/test_rules.py -k test_clean",
        ExecutionContext(
            command="pytest tests/unit/test_rules.py -k test_clean",
            working_dir=str(_REPO_ROOT),
            modified_files=("harness/rules/engine.py",),
        ),
    )
    assert valid_res.status == GateStatus.ALLOW

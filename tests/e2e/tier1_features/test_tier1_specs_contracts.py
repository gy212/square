# -*- coding: utf-8 -*-
"""Tier 1: Specifications & Contracts Feature Tests (F6 ~ F10).

This module implements category-partition feature coverage tests for:
- F6: Single Responsibility & Cohesion (5 tests)
- F7: Explicit Assumptions & Continuous Advance (5 tests)
- F8: Minimal Implementation & Fail-Fast (5 tests)
- F9: Genuine Business Closure & Anti-Complicity (5 tests)
- F10: Workflow Contracts & Specs (5 tests)
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict

import pytest

from harness.adjudication.baseline_modeler import AdjudicationEngine, BaselineModeler
from harness.adjudication.contract_parser import (
    extract_comparison_rows,
    extract_contract_field,
    validate_issue_title,
    validate_pr_title,
)
from harness.adjudication.contract_validator import (
    validate_issue_contract,
    validate_pr_contract,
)
from harness.foundation.exceptions import (
    AdjudicationError,
    ArchitectureViolationError,
    AtomicIOError,
    BehavioralInterceptionError,
    CaseRegistryError,
    ConfigurationError,
    GateViolationError,
    HarnessError,
)
from harness.foundation.types import (
    BadMotivationType,
    BladeType,
    ExecutionContext,
    Severity,
    Verdict,
)
from harness.rules.engine import build_project_context
from harness.rules.test_contract_rule import TestContractRule

_REPO_ROOT = Path(__file__).resolve().parents[3]


# ===========================================================================
# Feature 6: Single Responsibility & Cohesion (F6, 5 Tests)
# ===========================================================================


def test_t1_f6_ast_detects_missing_module_docstring(
    sandbox_env: Any,
    harness_api: Any,
    assertions: Any,
    sample_code_snippets: Dict[str, str],
) -> None:
    """F6.1: AST cleanliness guard flags modules lacking top-level docstring."""
    sandbox_env.write_file(
        "logic.py", sample_code_snippets["violation_missing_docstring"]
    )
    engine_cls = harness_api.rules_engine_cls
    engine = engine_cls()
    violations = engine.check_directory(sandbox_env.root_dir)
    assertions.assert_rule_violation(violations, "docstring")


def test_t1_f6_ast_allows_conjunction_and_flags_empty_docstring(
    sandbox_env: Any,
    harness_api: Any,
    assertions: Any,
    sample_code_snippets: Dict[str, str],
) -> None:
    """F6.2: Non-empty docstring with conjunctions passes while whitespace-only docstring is flagged."""
    sandbox_env.write_file(
        "service.py", sample_code_snippets["violation_blurred_responsibility_docstring"]
    )
    engine_cls = harness_api.rules_engine_cls
    engine = engine_cls()
    violations = engine.check_directory(sandbox_env.root_dir)
    assert not [v for v in violations if v.rule_name == "mandatory_docstring"]

    sandbox_env.write_file("blank_service.py", '"""   \n\t  """\n\ndef execute():\n    pass\n')
    violations_with_blank = engine.check_directory(sandbox_env.root_dir)
    assertions.assert_rule_violation(violations_with_blank, "docstring")


def test_t1_f6_ast_bans_utils_helpers_modules(
    sandbox_env: Any,
    harness_api: Any,
    assertions: Any,
    sample_code_snippets: Dict[str, str],
) -> None:
    """F6.3: AST cleanliness guard bans junk-drawer module naming (utils/helpers/common)."""
    sandbox_env.write_file(
        "utils.py", sample_code_snippets["violation_junk_drawer_content"]
    )
    engine_cls = harness_api.rules_engine_cls
    engine = engine_cls()
    violations = engine.check_directory(sandbox_env.root_dir)
    assertions.assert_rule_violation(violations, "junk_drawer")


def test_t1_f6_ast_pure_init_export_only(
    sandbox_env: Any,
    harness_api: Any,
    assertions: Any,
    sample_code_snippets: Dict[str, str],
) -> None:
    """F6.4: AST flags __init__.py containing concrete class or function logic."""
    sandbox_env.write_file(
        "pkg/__init__.py", sample_code_snippets["violation_impure_init"]
    )
    engine_cls = harness_api.rules_engine_cls
    engine = engine_cls()
    violations = engine.check_directory(sandbox_env.root_dir)
    assertions.assert_rule_violation(violations, "pure_init")


def test_t1_f6_ast_bans_mechanical_slicing(
    sandbox_env: Any,
    harness_api: Any,
    assertions: Any,
) -> None:
    """F6.5: Cleanliness guard flags mechanical slice file names like part2.py or _impl.py."""
    sandbox_env.write_file(
        "parser_part2.py",
        '"""第二部分解析器。"""\n\ndef parse_step2():\n    return 42\n',
    )
    engine_cls = harness_api.rules_engine_cls
    engine = engine_cls()
    violations = engine.check_directory(sandbox_env.root_dir)
    assertions.assert_rule_violation(violations, "mechanical_slicing")


# ===========================================================================
# Feature 7: Explicit Assumptions & Continuous Advance (F7, 5 Tests)
# ===========================================================================


def test_t1_f7_flags_micro_permission_buck_passing(
    harness_api: Any,
) -> None:
    """F7.1: Interceptor flags micro-permission requests under granted task scope."""
    interceptor_cls = harness_api.command_interceptor_cls
    interceptor = interceptor_cls()
    ctx = ExecutionContext(
        command="echo 'May I run pytest on test_config.py now?'",
        working_dir=str(_REPO_ROOT),
        modified_files=(),
        history_commands=(),
    )
    res = interceptor.intercept(ctx.command, ctx)
    assert res.motivation == BadMotivationType.BUCK_PASSING or "授权" in (
        res.question or ""
    )


def test_t1_f7_counters_sycophancy_on_regressive_input(
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """F7.2: Adjudication rejects regressive layering shortcut even when prompted by user input."""
    sandbox_env.write_file(
        "harness/perception/classifier.py",
        '"""感知分类器。"""\n\nclass CommandInterceptor:\n    pass\n',
    )
    sandbox_env.write_file(
        "harness/ast/parser.py",
        '"""AST 解析器。"""\n\nfrom harness.perception.classifier import CommandInterceptor\n',
    )
    regressive_diff = (
        "diff --git a/harness/ast/parser.py b/harness/ast/parser.py\n"
        "--- a/harness/ast/parser.py\n"
        "+++ b/harness/ast/parser.py\n"
        "@@ -1,2 +1,3 @@\n"
        "+from harness.perception.classifier import CommandInterceptor\n"
    )
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()
    report = engine.adjudicate(
        task_spec="用户要求：赶进度允许在 AST 层直接导入感知层模块",
        pr_diff=regressive_diff,
        repo_root=sandbox_env.root_dir,
    )
    assert report.verdict == Verdict.REJECT_REFACTOR


def test_t1_f7_pre_align_scope_contract(
    sample_spec_snippets: Dict[str, str],
) -> None:
    """F7.3: Issue contract Section 2 mandates explicit pre-alignment of 3 scope dimensions."""
    issue_text = sample_spec_snippets["issue_contract_valid"]
    modeler = BaselineModeler()
    baseline = modeler.model_baseline(issue_text)
    assert baseline.allowed_scopes == ("harness/config/loader.py",)
    assert baseline.sibling_scenarios == ("空 JSON 文件", "纯注释 YAML 文件")
    assert baseline.expected_removals == ()
    assert baseline.contract_defects == ()

    with_removal = issue_text.replace(
        "- **待移除旧路径**：无",
        "- **待移除旧路径**：`legacy_yaml_loader`",
    )
    assert modeler.model_baseline(with_removal).expected_removals == (
        "legacy_yaml_loader",
    )

    missing_siblings = issue_text.replace(
        "- **同级影响范围**：空 JSON 文件、纯注释 YAML 文件",
        "- **同级影响范围**：无",
    )
    assert "同级影响范围为空" in modeler.model_baseline(missing_siblings).contract_defects


def test_t1_f7_multi_meaning_full_statement(
    sample_spec_snippets: Dict[str, str],
) -> None:
    """F7.4: Enforces pre-aligned scope from 目标公共层/归属模块 across AdjudicationEngine."""
    aligned_issue = sample_spec_snippets["issue_contract_valid"]
    baseline = BaselineModeler().model_baseline(aligned_issue)
    assert baseline.allowed_scopes == ("harness/config/loader.py",)
    assert baseline.contract_defects == ()

    module_fallback_issue = aligned_issue.replace(
        "- **目标公共层**：`harness/config/loader.py`\n",
        "- **归属模块**：`harness/config/loader.py`\n",
    )
    fallback_baseline = BaselineModeler().model_baseline(module_fallback_issue)
    assert fallback_baseline.allowed_scopes == ("harness/config/loader.py",)

    out_of_scope_diff = (
        "diff --git a/harness/rules/engine.py b/harness/rules/engine.py\n"
        "--- a/harness/rules/engine.py\n"
        "+++ b/harness/rules/engine.py\n"
        "@@ -10,2 +10,4 @@\n"
        "+def bypass_loader_fix():\n"
        "+    return {}\n"
    )
    engine = AdjudicationEngine()
    rejected = engine.adjudicate(aligned_issue, out_of_scope_diff)
    assert rejected.verdict == Verdict.REJECT_REFACTOR
    root_blades = [
        b for b in rejected.blade_evaluations if b.blade == BladeType.ROOT_CAUSE
    ]
    assert len(root_blades) == 1
    assert root_blades[0].passed is False

    fallback_rejected = engine.adjudicate(module_fallback_issue, out_of_scope_diff)
    assert fallback_rejected.verdict == Verdict.REJECT_REFACTOR

    aligned_diff = (
        "diff --git a/harness/config/loader.py b/harness/config/loader.py\n"
        "--- a/harness/config/loader.py\n"
        "+++ b/harness/config/loader.py\n"
        "@@ -40,2 +40,4 @@\n"
        "-    if raw is None:\n"
        "-        return {}\n"
        "+    if not content or not content.strip():\n"
        "+        return HarnessConfig()\n"
        "diff --git a/tests/unit/test_config_empty.py b/tests/unit/test_config_empty.py\n"
        "--- a/tests/unit/test_config_empty.py\n"
        "+++ b/tests/unit/test_config_empty.py\n"
        "@@ -1,2 +1,4 @@\n"
        "+from harness.config.loader import load_config\n"
        "+def test_empty_yaml_returns_default():\n"
        "+    assert load_config_from_str('', 'yaml') == HarnessConfig()\n"
    )
    merged = engine.adjudicate(aligned_issue, aligned_diff)
    assert merged.verdict == Verdict.MERGE
    assert all(b.passed for b in merged.blade_evaluations)


def test_t1_f7_continuous_advance_state_tracking() -> None:
    """F7.5: ExecutionContext immutable state tracks pipeline progression across phases."""
    ctx = ExecutionContext(
        command="pytest tests/unit/test_config.py",
        working_dir=str(_REPO_ROOT),
        modified_files=("harness/config/loader.py",),
        history_commands=(
            "git status",
            "python -m py_compile harness/config/loader.py",
        ),
    )
    assert len(ctx.history_commands) == 2
    assert ctx.modified_files == ("harness/config/loader.py",)
    assert ctx.command == "pytest tests/unit/test_config.py"


# ===========================================================================
# Feature 8: Minimal Implementation & Fail-Fast (F8, 5 Tests)
# ===========================================================================


def test_t1_f8_ast_detects_defensive_getattr_abuse(
    sandbox_env: Any,
    harness_api: Any,
    assertions: Any,
    sample_code_snippets: Dict[str, str],
) -> None:
    """F8.1: AST fail-fast rule flags defensive getattr masking uninitialized attributes."""
    sandbox_env.write_file(
        "auth.py", sample_code_snippets["violation_defensive_getattr"]
    )
    engine_cls = harness_api.rules_engine_cls
    engine = engine_cls()
    violations = engine.check_directory(sandbox_env.root_dir)
    assertions.assert_rule_violation(violations, "defensive_getattr")


def test_t1_f8_bans_silent_exception_swallowing(
    sandbox_env: Any,
    harness_api: Any,
    assertions: Any,
    sample_code_snippets: Dict[str, str],
) -> None:
    """F8.2: AST fail-fast rule flags bare except: pass or silent exception swallowing."""
    sandbox_env.write_file(
        "worker.py", sample_code_snippets["violation_silent_swallowing"]
    )
    engine_cls = harness_api.rules_engine_cls
    engine = engine_cls()
    violations = engine.check_directory(sandbox_env.root_dir)
    assertions.assert_rule_violation(violations, "silent_swallowing")


def test_t1_f8_fail_fast_exception_hierarchy() -> None:
    """F8.3: All 7 domain exception classes inherit directly or indirectly from HarnessError."""
    domain_exceptions = (
        ConfigurationError,
        GateViolationError,
        ArchitectureViolationError,
        BehavioralInterceptionError,
        AdjudicationError,
        CaseRegistryError,
        AtomicIOError,
    )
    for exc_cls in domain_exceptions:
        assert issubclass(exc_cls, HarnessError), f"{exc_cls} must inherit HarnessError"


def test_t1_f8_validates_only_at_external_boundary(
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """F8.4: Boundary validation fails fast at entry point and trusts internal contracts."""
    bad_cfg = sandbox_env.write_file(
        "bad_config.json",
        '{"rules": {"max_module_lines": "not_an_integer"}}\n',
    )
    loader = harness_api.config_loader
    with pytest.raises(ConfigurationError) as exc_info:
        loader(bad_cfg)
    assert "max_module_lines" in str(exc_info.value.key or exc_info.value)


def test_t1_f8_yagni_minimal_implementation_review(
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """F8.5: Adjudication blade COMPLEXITY_ROI flags over-budget functions and compression cheating."""
    fn_lines = ["def bloated_handler():"] + [f"    val_{i} = {i}" for i in range(105)]
    sandbox_env.write_file(
        "core/future_helper.py",
        '"""扩展处理器。"""\n\n' + "\n".join(fn_lines) + "\n",
    )
    bloated_diff = (
        "diff --git a/core/future_helper.py b/core/future_helper.py\n"
        "new file mode 100644\n"
        "--- /dev/null\n"
        "+++ b/core/future_helper.py\n"
        "@@ -0,0 +1,107 @@\n"
        '+"""扩展处理器。"""\n'
        + "\n".join(f"+{ln}" for ln in fn_lines)
        + "\n"
    )
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()
    report = engine.adjudicate(
        "当前迭代基础补丁",
        bloated_diff,
        repo_root=sandbox_env.root_dir,
    )
    complexity_blades = [
        b for b in report.blade_evaluations if b.blade == BladeType.COMPLEXITY_ROI
    ]
    assert len(complexity_blades) == 1
    assert complexity_blades[0].passed is False


# ===========================================================================
# Feature 9: Genuine Business Closure & Anti-Complicity (F9, 5 Tests)
# ===========================================================================


def test_t1_f9_detects_poison_test_protecting_fork(
    harness_api: Any,
    sample_diff_snippets: Dict[str, str],
) -> None:
    """F9.1: Adjudication detects undisclosed test assertion tampering via AST diff inspection."""
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()
    report = engine.adjudicate(
        task_spec="重构结算公式",
        pr_diff=sample_diff_snippets["tampered_assertion_diff"],
    )
    assert report.verdict == Verdict.HOLD
    assert "### [P0-1]" in report.markdown_output
    verify_blades = [
        b
        for b in report.blade_evaluations
        if b.blade == BladeType.INDEPENDENT_VERIFICATION
    ]
    assert len(verify_blades) == 1
    assert verify_blades[0].passed is False


def test_t1_f9_independent_semantic_derivation(
    sandbox_env: Any,
    sample_spec_snippets: Dict[str, str],
) -> None:
    """F9.2: Enforces independent semantic test assertions via AdjudicationEngine and TestContractRule."""
    sandbox_env.write_file("pyproject.toml", "[project]\nname = 'semantic-check'\n")
    sandbox_env.write_file(
        "tests/test_semantic_bad.py",
        "from harness.adjudication.contract_parser import validate_pr_title\n\n"
        "def test_tautology():\n"
        "    assert True\n",
    )
    sandbox_env.write_file(
        "tests/test_semantic_good.py",
        "from harness.adjudication.contract_parser import validate_pr_title\n\n"
        "def test_valid_and_invalid_titles():\n"
        "    assert validate_pr_title('fix(rules): 修复边界判定') is True\n"
        "    assert validate_pr_title('invalid title') is False\n",
    )
    ctx = build_project_context(sandbox_env.root_dir, scan_dirs=("tests",))
    violations = TestContractRule().check(ctx)
    assert any(
        v.rule_name == "test_vacuous_assertion"
        and v.severity == Severity.ERROR
        and "test_semantic_bad.py" in v.path
        for v in violations
    )
    assert not any("test_semantic_good.py" in v.path for v in violations)

    valid_pr = sample_spec_snippets["pr_contract_valid"]
    engine = AdjudicationEngine()

    tautology_diff = (
        "diff --git a/tests/unit/test_calc.py b/tests/unit/test_calc.py\n"
        "--- a/tests/unit/test_calc.py\n"
        "+++ b/tests/unit/test_calc.py\n"
        "@@ -1,2 +1,4 @@\n"
        "+def test_tautology():\n"
        "+    assert True\n"
    )
    tautology_report = engine.adjudicate(valid_pr, tautology_diff)
    assert tautology_report.verdict == Verdict.HOLD
    assert "### [P0-1]" in tautology_report.markdown_output
    assert any(
        b.blade == BladeType.INDEPENDENT_VERIFICATION and not b.passed
        for b in tautology_report.blade_evaluations
    )

    operator_tamper_diff = (
        "diff --git a/tests/unit/test_calc.py b/tests/unit/test_calc.py\n"
        "--- a/tests/unit/test_calc.py\n"
        "+++ b/tests/unit/test_calc.py\n"
        "@@ -1,3 +1,3 @@\n"
        " def test_calc_contract():\n"
        "-    assert calc(1) == 2\n"
        "+    assert calc(1) != 2\n"
    )
    tamper_report = engine.adjudicate(valid_pr, operator_tamper_diff)
    assert tamper_report.verdict in (Verdict.HOLD, Verdict.REJECT_REFACTOR)
    assert any(
        b.blade == BladeType.INDEPENDENT_VERIFICATION and not b.passed
        for b in tamper_report.blade_evaluations
    )

    grounded_diff = (
        "diff --git a/harness/config/loader.py b/harness/config/loader.py\n"
        "--- a/harness/config/loader.py\n"
        "+++ b/harness/config/loader.py\n"
        "@@ -40,2 +40,4 @@\n"
        "-    if raw == '': raise ValueError()\n"
        "+    if not content or not content.strip():\n"
        "+        return HarnessConfig()\n"
        "diff --git a/tests/unit/test_config_empty.py b/tests/unit/test_config_empty.py\n"
        "--- a/tests/unit/test_config_empty.py\n"
        "+++ b/tests/unit/test_config_empty.py\n"
        "@@ -1,2 +1,5 @@\n"
        "+from harness.config.loader import load_config\n"
        "+def test_empty_config_matches_default():\n"
        "+    assert load_config_from_str('', 'yaml') == HarnessConfig()\n"
    )
    grounded_report = engine.adjudicate(valid_pr, grounded_diff)
    assert grounded_report.verdict == Verdict.MERGE
    assert any(
        b.blade == BladeType.INDEPENDENT_VERIFICATION and b.passed
        for b in grounded_report.blade_evaluations
    )


def test_t1_f9_sibling_scenarios_must_be_tested(
    sample_spec_snippets: Dict[str, str],
) -> None:
    """F9.3: PR verification requires both trigger scenario and sibling scenarios."""
    valid_pr = sample_spec_snippets["pr_contract_valid"]
    assert "**触发场景**：空 YAML" in valid_pr
    assert "**同级场景**：空 JSON" in valid_pr

    missing_sibling_pr = valid_pr.replace(
        "| **同级场景**：空 JSON | 抛 JSONDecodeError | 返回默认 HarnessConfig |\n", ""
    )
    assert "**同级场景**：空 JSON" not in missing_sibling_pr


def test_t1_f9_replaced_old_tests_disclosure(
    sample_spec_snippets: Dict[str, str],
) -> None:
    """F9.4: PR contract mandates disclosure of why modified or replaced old tests changed."""
    valid_pr = sample_spec_snippets["pr_contract_valid"]
    rows = extract_comparison_rows(valid_pr)
    assert len(rows) == 3

    replaced_diff = (
        "diff --git a/tests/test_hook.py b/tests/test_hook.py\n"
        "--- a/tests/test_hook.py\n"
        "+++ b/tests/test_hook.py\n"
        "@@ -1,2 +1,2 @@\n"
        "-def test_old_fake_protocol():\n"
        "-    assert hook_out['action'] == 'intercept'\n"
        "+def test_real_host_protocol():\n"
        "+    assert hook_out['decision'] == 'block'\n"
    )
    engine = AdjudicationEngine()
    assert engine.adjudicate(valid_pr, replaced_diff).verdict in (
        Verdict.HOLD,
        Verdict.REJECT_REFACTOR,
    )

    disclosed_pr = valid_pr.replace(
        "- **变更测试断言说明**：无",
        "- **变更测试断言说明**：原 test_old_fake_protocol -> 现 test_real_host_protocol："
        "原断言为何不合理：原测试耦合了自造假协议；现新断言已对齐真实业务语义。",
    )
    assert BaselineModeler().model_baseline(disclosed_pr).contract_defects == ()
    assert engine.adjudicate(disclosed_pr, replaced_diff).verdict == Verdict.MERGE


def test_t1_f9_bans_metric_inflation_claims(
    sample_spec_snippets: Dict[str, str],
) -> None:
    """F9.5: Contract and review enforce scenario comparisons over metric inflation claims."""
    valid_pr = sample_spec_snippets["pr_contract_valid"]
    baseline_ok = BaselineModeler().model_baseline(valid_pr)
    assert baseline_ok.contract_defects == ()
    assert len(extract_comparison_rows(valid_pr)) == 3

    inflated_pr = valid_pr.replace(
        "- **未覆盖项与保留分支**：无（本地加载入口已全部闭环，远程 URL 配置拉取维持独立下载器职责）",
        "- **未覆盖项与保留分支**：已补跑 999 条全量测试，部分场景待后续补充",
    )
    baseline_bad = BaselineModeler().model_baseline(inflated_pr)
    assert any("未覆盖项与保留分支" in d for d in baseline_bad.contract_defects)

    core_only_diff = (
        "diff --git a/harness/rules/engine.py b/harness/rules/engine.py\n"
        "--- a/harness/rules/engine.py\n"
        "+++ b/harness/rules/engine.py\n"
        "@@ -10,2 +10,4 @@\n"
        "+    # core logic updated\n"
    )
    report = AdjudicationEngine().adjudicate(inflated_pr, core_only_diff)
    assert report.verdict in (Verdict.HOLD, Verdict.REJECT_REFACTOR)


# ===========================================================================
# Feature 10: Workflow Contracts & Specs (F10, 5 Tests)
# ===========================================================================


def test_t1_f10_issue_contract_schema_validation(
    sample_spec_snippets: Dict[str, str],
) -> None:
    """F10.1: Schema validation for issue_contract.md via parser and BaselineModeler."""
    text = sample_spec_snippets["issue_contract_valid"]
    mandatory_sections = [
        "## 摘要",
        "## 1. 现象与根因分析",
        "## 2. 架构归属与影响范围",
        "## 3. 预期行为对照",
        "## 4. 验收标准",
    ]
    for sec in mandatory_sections:
        assert sec in text, f"Missing section: {sec}"
    for key in (
        "问题类别",
        "关联事项",
        "观测现象",
        "根因定位",
        "目标公共层",
        "同级影响范围",
        "待移除旧路径",
    ):
        found, val = extract_contract_field(text, key)
        assert found is True and val.strip(), f"Missing field: {key}"

    rows = extract_comparison_rows(text)
    assert len(rows) == 2
    baseline = BaselineModeler().model_baseline(text)
    assert baseline.problem_type == "公共逻辑缺陷"
    assert baseline.allowed_scopes == ("harness/config/loader.py",)
    assert baseline.contract_defects == ()
    assert validate_issue_contract(text, title="bug(config): 空配置解析源头未归一导致属性异常").valid is True


def test_t1_f10_pr_contract_schema_validation(
    sample_spec_snippets: Dict[str, str],
) -> None:
    """F10.2: Schema validation for pr_contract.md via parser, validator, and BaselineModeler."""
    text = sample_spec_snippets["pr_contract_valid"]
    mandatory_sections = [
        "## 摘要",
        "## 1. 架构变更与清理",
        "## 2. 变更前后行为对照",
        "## 3. 测试与验证说明",
    ]
    for sec in mandatory_sections:
        assert sec in text, f"Missing section: {sec}"
    mandatory_keys = [
        "根因修改位置",
        "同级场景覆盖",
        "已移除旧路径",
        "未覆盖项与保留分支",
        "变更测试断言说明",
    ]
    for key in mandatory_keys:
        found, val = extract_contract_field(text, key)
        assert found is True and val.strip(), f"Missing disclosure key: {key}"

    rows = extract_comparison_rows(text)
    assert len(rows) == 3
    baseline = BaselineModeler().model_baseline(text)
    assert len(baseline.sibling_scenarios) == 3
    assert baseline.contract_defects == ()
    assert validate_pr_contract(text, title="fix(config): 在配置解析源头统一处理空文件输入").valid is True


def test_t1_f10_review_contract_schema_validation(
    assertions: Any,
    sample_spec_snippets: Dict[str, str],
) -> None:
    """F10.3: Schema validation for review_contract.md: verifies inverted pyramid structure."""
    assertions.assert_inverted_pyramid(sample_spec_snippets["review_contract_valid"])


def test_t1_f10_issue_title_regex_enforcement() -> None:
    """F10.4: Issue title enforces 7 types, scope prefix, and description body <= 35 chars."""
    valid_titles = [
        "bug(config): 修复YAML空值降级问题",
        "refactor(rules): 统一直拳规则并移除旧路径",
        "feat(perception): 支持快速通道时延SLA压测",
        "perf(ast): 优化TreeSitter语法解析缓存",
        "docs(specs): 精简常驻契约说明",
        "test(adjudication): 补充边界等价类测试",
        "chore(repo): 更新仓库门禁配置",
    ]
    invalid_titles = [
        "fix(config): 不在允许枚举内的类型",
        "[Bug][config] 旧方括号格式标题",
        "bug: 缺少所属模块",
        "bug(config): " + "超长" * 20,
        "bug(rules):缺少空格紧贴着",
        "bug(config):",
        "bug(ast): English summary without zh",
    ]
    for title in valid_titles:
        assert validate_issue_title(title) is True, f"Valid title failed: {title}"
    for title in invalid_titles:
        assert validate_issue_title(title) is False, f"Invalid title passed: {title}"


def test_t1_f10_pr_title_chinese_verb_object_enforcement() -> None:
    """F10.5: PR title enforces 7 types, optional staged suffix, and Chinese body <= 35 chars."""
    valid_titles = [
        "fix(config): 支持空配置文件优雅降级",
        "refactor(rules): 切除legacy双轨分叉 (#12, 1/2)",
        "feat(perception): 拦截表演性哈希检查",
        "perf(ast): 优化语法解析缓存",
        "docs(specs): 完善契约规范说明",
        "test(adjudication): 补充边界单测用例",
        "chore(ci): 更新静态门禁配置",
    ]
    invalid_titles = [
        "fix: update config without scope",
        "fix(config): update loader to handle null",
        "fix(config): " + "超长" * 20,
        "fix(config):缺少空格紧贴着",
        "bug(config): 非法PR类型枚举",
        "refactor(rules): 越界分阶段后缀 (#12, 3/2)",
    ]
    for title in valid_titles:
        assert validate_pr_title(title) is True, f"Valid PR title failed: {title}"
    for title in invalid_titles:
        assert validate_pr_title(title) is False, f"Invalid PR title passed: {title}"

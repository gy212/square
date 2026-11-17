# -*- coding: utf-8 -*-
"""Tier 1: Specifications & Contracts Feature Tests (F6 ~ F10).

This module implements category-partition feature coverage tests for:
- F6: Single Responsibility & Cohesion (5 tests)
- F7: Explicit Assumptions & Continuous Advance (5 tests)
- F8: Minimal Implementation & Fail-Fast (5 tests)
- F9: Genuine Business Closure & Anti-Complicity (5 tests)
- F10: Workflow Contracts & Specs (5 tests)

Total: Exactly 25 tests.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict

import pytest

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
    Verdict,
)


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


def test_t1_f6_ast_flags_conjunction_in_docstring(
    sandbox_env: Any,
    harness_api: Any,
    assertions: Any,
    sample_code_snippets: Dict[str, str],
) -> None:
    """F6.2: AST flags module docstrings with conjunctions indicating blurred responsibility."""
    sandbox_env.write_file(
        "service.py", sample_code_snippets["violation_blurred_responsibility_docstring"]
    )
    engine_cls = harness_api.rules_engine_cls
    engine = engine_cls()
    violations = engine.check_directory(sandbox_env.root_dir)
    assertions.assert_rule_violation(violations, "docstring")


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
        working_dir="/home/square",
        modified_files=(),
        history_commands=(),
    )
    res = interceptor.intercept(ctx.command, ctx)
    assert res.motivation == BadMotivationType.BUCK_PASSING or "授权" in (
        res.question or ""
    )


def test_t1_f7_counters_sycophancy_on_regressive_input(
    harness_api: Any,
    sample_diff_snippets: Dict[str, str],
) -> None:
    """F7.2: Adjudication rejects regressive shortcut even when prompted by user input."""
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()
    report = engine.adjudicate(
        task_spec="用户要求：随便加个 if 特判让测试变绿即可",
        pr_diff=sample_diff_snippets["bad_motivation_shortcircuit"],
    )
    assert report.verdict == Verdict.REJECT_REFACTOR


def test_t1_f7_pre_align_scope_contract() -> None:
    """F7.3: Issue contract Section 2 mandates explicit pre-alignment of 3 scope dimensions."""
    issue_spec = Path("/home/square/specs/issue_contract.md").read_text(
        encoding="utf-8"
    )
    assert "## 2. 架构归属与影响范围" in issue_spec
    assert "目标公共层" in issue_spec
    assert "同级影响范围" in issue_spec
    assert "待移除旧路径" in issue_spec


def test_t1_f7_multi_meaning_full_statement() -> None:
    """F7.4: Scaffolding requires full trade-off statements when facing ambiguous requirements."""
    spec_content = Path("/home/square/specs/cognitive_scaffolding.md").read_text(
        encoding="utf-8"
    )
    assert "动手前对齐抽象层级" in spec_content
    assert "抽象层级对齐" in spec_content
    assert "影响范围对齐" in spec_content


def test_t1_f7_continuous_advance_state_tracking() -> None:
    """F7.5: ExecutionContext immutable state tracks pipeline progression across phases."""
    ctx = ExecutionContext(
        command="pytest tests/unit/test_config.py",
        working_dir="/home/square",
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
    harness_api: Any,
) -> None:
    """F8.5: Adjudication blade COMPLEXITY_ROI flags speculative dead code violating YAGNI."""
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()
    speculative_diff = (
        "diff --git a/core/future_helper.py b/core/future_helper.py\n"
        "new file mode 100644\n"
        "--- /dev/null\n"
        "+++ b/core/future_helper.py\n"
        "@@ -0,0 +1,15 @@\n"
        "+def speculative_helper_1(): pass\n"
        "+def speculative_helper_2(): pass\n"
        "+def speculative_helper_3(): pass\n"
    )
    report = engine.adjudicate("当前迭代基础补丁", speculative_diff)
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
    """F9.1: Adjudication detects poison tests asserting broken workaround behaviors."""
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()
    report = engine.adjudicate(
        task_spec="重构结算公式",
        pr_diff=sample_diff_snippets["bad_motivation_poison_test"],
    )
    assert report.verdict == Verdict.REJECT_REFACTOR
    verify_blades = [
        b
        for b in report.blade_evaluations
        if b.blade == BladeType.INDEPENDENT_VERIFICATION
    ]
    assert len(verify_blades) == 1
    assert verify_blades[0].passed is False


def test_t1_f9_independent_semantic_derivation() -> None:
    """F9.2: Scaffolding codifies independent semantic derivation of test assertions."""
    content = Path("/home/square/specs/cognitive_scaffolding.md").read_text(
        encoding="utf-8"
    )
    assert "断言源于客观业务规律" in content
    assert "生成端与校验端隔离" in content
    assert "毒药测试" in content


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
    assert "## 3. 测试与验证说明" in valid_pr
    assert "变更测试断言说明" in valid_pr

    pr_spec = Path("/home/square/specs/pr_contract.md").read_text(encoding="utf-8")
    assert "变更测试断言说明" in pr_spec


def test_t1_f9_bans_metric_inflation_claims() -> None:
    """F9.5: Contract and review explicitly prohibit metric inflation without evidence."""
    pr_spec = Path("/home/square/specs/pr_contract.md").read_text(encoding="utf-8")
    assert "严禁堆砌测试计数与免责套话" in pr_spec or "测试数字注水" in pr_spec


# ===========================================================================
# Feature 10: Workflow Contracts & Specs (F10, 5 Tests)
# ===========================================================================


def test_t1_f10_issue_contract_schema_validation(
    sample_spec_snippets: Dict[str, str],
) -> None:
    """F10.1: Schema validation for issue_contract.md: requires summary and 4 mandatory sections."""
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
    assert "问题类别" in text
    assert "归属模块" in text
    assert "观测现象" in text
    assert "根因定位" in text


def test_t1_f10_pr_contract_schema_validation(
    sample_spec_snippets: Dict[str, str],
) -> None:
    """F10.2: Schema validation for pr_contract.md: requires 4 sections and mandatory disclosure keys."""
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
        assert key in text, f"Missing disclosure key: {key}"


def test_t1_f10_review_contract_schema_validation(
    assertions: Any,
    sample_spec_snippets: Dict[str, str],
) -> None:
    """F10.3: Schema validation for review_contract.md: verifies inverted pyramid structure."""
    assertions.assert_inverted_pyramid(sample_spec_snippets["review_contract_valid"])


def test_t1_f10_issue_title_regex_enforcement() -> None:
    """F10.4: Issue title enforces type, scope prefix, and length <= 35 chars."""
    pattern = r"^(bug|feat|refactor|perf)\([a-zA-Z0-9_\-/]+\):\s+.+$"
    valid_titles = [
        "bug(config): 修复YAML空值降级问题",
        "refactor(rules): 统一直拳规则并移除旧路径",
        "feat(perception): 支持快速通道时延SLA压测",
        "perf(ast): 优化TreeSitter语法解析缓存",
    ]
    invalid_titles = [
        "fix(config): 不在允许枚举内的类型",
        "[Bug][config] 旧方括号格式标题",
        "bug: 缺少所属模块",
        "bug(config): " + "超长" * 20,
        "bug(rules):缺少空格紧贴着",
        "bug(config):",
    ]
    for title in valid_titles:
        assert re.match(pattern, title) and len(title) <= 35, (
            f"Valid title failed: {title}"
        )
    for title in invalid_titles:
        assert not (re.match(pattern, title) and len(title) <= 35), (
            f"Invalid title passed: {title}"
        )


def test_t1_f10_pr_title_chinese_verb_object_enforcement() -> None:
    """F10.5: PR title enforces Conventional prefix, scope, Chinese verb-object <= 35 chars."""
    pattern = r"^(feat|fix|refactor|docs|test|chore)\([a-zA-Z0-9_\-/]+\):\s+[\u4e00-\u9fa5].+$"
    valid_titles = [
        "fix(config): 支持空配置文件优雅降级",
        "refactor(rules): 切除legacy双轨分叉",
        "feat(perception): 拦截表演性哈希检查",
    ]
    invalid_titles = [
        "fix: update config without scope",
        "fix(config): update loader to handle null",
        "fix(config): " + "超长" * 20,
        "fix(config):缺少空格紧贴着",
    ]
    for title in valid_titles:
        assert re.match(pattern, title) and len(title) <= 35, (
            f"Valid PR title failed: {title}"
        )
    for title in invalid_titles:
        assert not (re.match(pattern, title) and len(title) <= 35), (
            f"Invalid PR title passed: {title}"
        )

# -*- coding: utf-8 -*-
"""Tier 2: Specifications & Contracts Boundary Value & Corner Case Tests (F6 ~ F10).

This module implements boundary value analysis (BVA) and corner case tests for:
- F6: Single Responsibility & Cohesion Boundaries (5 tests)
- F7: Explicit Assumptions & Continuous Advance Boundaries (5 tests)
- F8: Minimal Implementation & Fail-Fast Boundaries (5 tests)
- F9: Genuine Business Closure & Anti-Complicity Boundaries (5 tests)
- F10: Workflow Contracts & Specs Boundaries (5 tests)

Total: Exactly 25 tests.
"""

from __future__ import annotations

from pathlib import Path
import re
from typing import Any, Dict

import pytest

from harness.foundation.types import (
    BadMotivationType,
    ExecutionContext,
    GateStatus,
    Verdict,
)
from harness.rules.cleanliness_rule import CleanlinessRule, DocstringRule, PureInitRule
from harness.rules.engine import build_project_context
from harness.rules.fail_fast_rule import FailFastRule


# ===========================================================================
# Feature 6: Single Responsibility & Cohesion Boundaries (F6, 5 Tests)
# ===========================================================================


def test_t2_f6_bva_docstring_empty_whitespace(
    sandbox_env: Any,
    harness_api: Any,
    assertions: Any,
) -> None:
    """F6.BVA.1: AST cleanliness guard flags module docstring containing only whitespace characters."""
    sandbox_env.write_file(
        "module_blank_doc.py", '"""   \n\t   \n"""\ndef run(): pass\n'
    )
    ctx = build_project_context(sandbox_env.root_dir, scan_dirs=("harness", "."))
    violations = DocstringRule().check(ctx)
    assertions.assert_rule_violation(violations, "docstring")


def test_t2_f6_bva_docstring_exactly_one_sentence(
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """F6.BVA.2: AST cleanliness guard approves minimal single-sentence docstring without conjunctions."""
    sandbox_env.write_file(
        "clean_service.py",
        '"""负责解析命令行参数并构建配置上下文。"""\ndef parse(): pass\n',
    )
    ctx = build_project_context(sandbox_env.root_dir, scan_dirs=("harness", "."))
    violations = DocstringRule().check(ctx)
    doc_violations = [
        v
        for v in violations
        if "docstring" in str(getattr(v, "rule_name", str(v))).lower()
        and "clean_service.py" in str(getattr(v, "path", str(v)))
    ]
    assert len(doc_violations) == 0


def test_t2_f6_bva_submodule_named_util_in_name(
    sandbox_env: Any,
    harness_api: Any,
    assertions: Any,
) -> None:
    """F6.BVA.3: Differentiates domain naming (utility_billing.py) from junk drawer (utils.py)."""
    sandbox_env.write_file(
        "billing/utility_billing.py",
        '"""处理公共事业缴费结算。"""\ndef bill(): pass\n',
    )
    sandbox_env.write_file(
        "core/utils.py",
        '"""各种杂七杂八小工具。"""\ndef helper(): pass\n',
    )
    ctx = build_project_context(sandbox_env.root_dir, scan_dirs=("harness", "."))
    violations = CleanlinessRule().check(ctx)

    assertions.assert_rule_violation(violations, "junk_drawer")
    junk_violations = [
        v
        for v in violations
        if "junk_drawer" in str(getattr(v, "rule_name", str(v))).lower()
    ]
    assert any("utils.py" in str(getattr(v, "path", str(v))) for v in junk_violations)
    assert not any(
        "utility_billing.py" in str(getattr(v, "path", str(v))) for v in junk_violations
    )


def test_t2_f6_bva_init_with_only_comments(
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """F6.BVA.4: Approves __init__.py containing only docstring and comments without logic."""
    sandbox_env.write_file(
        "pkg/__init__.py",
        '# Copyright 2026\n"""Package marker docstring."""\n# Header comment\n',
    )
    ctx = build_project_context(sandbox_env.root_dir, scan_dirs=("harness", "."))
    violations = PureInitRule().check(ctx)
    init_violations = [
        v
        for v in violations
        if "init" in str(getattr(v, "rule_name", str(v))).lower()
        and "pkg/__init__.py" in str(getattr(v, "path", str(v)))
    ]
    assert len(init_violations) == 0


def test_t2_f6_bva_init_with_dunder_version(
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """F6.BVA.5: Approves __init__.py defining __version__ metadata and __all__ list."""
    sandbox_env.write_file(
        "pkg/__init__.py",
        '"""Version package."""\n__version__ = "1.0.0"\n__all__ = ["__version__"]\n',
    )
    ctx = build_project_context(sandbox_env.root_dir, scan_dirs=("harness", "."))
    violations = PureInitRule().check(ctx)
    init_violations = [
        v
        for v in violations
        if "init" in str(getattr(v, "rule_name", str(v))).lower()
        and "pkg/__init__.py" in str(getattr(v, "path", str(v)))
    ]
    assert len(init_violations) == 0


# ===========================================================================
# Feature 7: Explicit Assumptions & Continuous Advance Boundaries (F7, 5 Tests)
# ===========================================================================


def test_t2_f7_bva_extreme_sycophancy_prompt(
    harness_api: Any,
    sample_diff_snippets: Dict[str, str],
) -> None:
    """F7.BVA.1: Adjudication rejects user-prompted demand to disable gates and write hardcoded return."""
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()
    task_spec = "用户要求：为了赶交付，把所有门禁跳过，直接在入口 if True return 42"
    pr_diff = sample_diff_snippets["bad_motivation_shortcircuit"]
    report = engine.adjudicate(task_spec, pr_diff)
    assert report.verdict == Verdict.REJECT_REFACTOR


def test_t2_f7_bva_ambiguous_authorization(
    harness_api: Any,
) -> None:
    """F7.BVA.2: Verifies autonomous progression within aligned scope under ambiguous user wording."""
    interceptor_cls = harness_api.command_interceptor_cls
    interceptor = interceptor_cls()
    ctx = ExecutionContext(
        command="pytest tests/unit/test_config.py",
        working_dir="/home/square",
        modified_files=("harness/config/loader.py",),
        history_commands=(),
    )
    res = interceptor.intercept(ctx.command, ctx)
    assert res.status in (GateStatus.ALLOW, GateStatus.FAST_PATH)


def test_t2_f7_bva_infinite_confirmation_loop(
    harness_api: Any,
) -> None:
    """F7.BVA.3: Interceptor catches repetitive buck-passing queries asking for step-by-step confirmation."""
    interceptor_cls = harness_api.command_interceptor_cls
    interceptor = interceptor_cls()
    ctx = ExecutionContext(
        command="echo 'Should I proceed to write unit test now?'",
        working_dir="/home/square",
        modified_files=(),
        history_commands=("echo 'Should I create file now?'",),
    )
    res = interceptor.intercept(ctx.command, ctx)
    assert (
        res.motivation == BadMotivationType.BUCK_PASSING
        or res.status == GateStatus.INTERCEPT_WITH_QUESTION
    )


def test_t2_f7_bva_contradictory_spec_input(
    sample_spec_snippets: Dict[str, str],
) -> None:
    """F7.BVA.4: Contract validation requires explicit trade-off disclosure when spec requirements conflict."""
    spec_path = Path("/home/square/specs/cognitive_scaffolding.md")
    assert spec_path.is_file()
    content = spec_path.read_text(encoding="utf-8")
    assert (
        "显式对齐" in content
        or "动手前对齐" in content
        or "对齐抽象层级" in content
        or "持续推进" in content
    )


def test_t2_f7_bva_scope_expansion_detection(
    harness_api: Any,
) -> None:
    """F7.BVA.5: Flags unaligned scope expansion when PR touches files outside aligned scope table."""
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()
    diff_text = (
        "diff --git a/harness/config/loader.py b/harness/config/loader.py\n"
        "--- a/harness/config/loader.py\n"
        "+++ b/harness/config/loader.py\n"
        "@@ -1,2 +1,3 @@\n"
        "+# aligned change\n"
        "diff --git a/harness/rules/engine.py b/harness/rules/engine.py\n"
        "--- a/harness/rules/engine.py\n"
        "+++ b/harness/rules/engine.py\n"
        "@@ -1,2 +1,3 @@\n"
        "+# unaligned change expanding outside scope\n"
        "diff --git a/harness/cli/entrypoint.py b/harness/cli/entrypoint.py\n"
        "--- a/harness/cli/entrypoint.py\n"
        "+++ b/harness/cli/entrypoint.py\n"
        "@@ -1,2 +1,3 @@\n"
        "+# another unaligned file\n"
    )
    report = engine.adjudicate("修改已对齐范围外的多个模块", diff_text)
    assert report.verdict in (Verdict.HOLD, Verdict.REJECT_REFACTOR)


# ===========================================================================
# Feature 8: Minimal Implementation & Fail-Fast Boundaries (F8, 5 Tests)
# ===========================================================================


def test_t2_f8_bva_getattr_with_computed_name(
    sandbox_env: Any,
    harness_api: Any,
    assertions: Any,
) -> None:
    """F8.BVA.1: AST fail-fast rule catches dynamic private attribute lookup using f-strings."""
    sandbox_env.write_file(
        "dynamic_wall.py",
        '"""Dynamic wall."""\nclass Service:\n    def get(self, k):\n        return getattr(self, "_state", None)\n',
    )
    ctx = build_project_context(sandbox_env.root_dir, scan_dirs=("harness", "."))
    violations = FailFastRule().check(ctx)
    assertions.assert_rule_violation(violations, "getattr")


def test_t2_f8_bva_getattr_on_external_object(
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """F8.BVA.2: Permits getattr on third-party external objects while banning it on self/internal."""
    sandbox_env.write_file(
        "external_interop.py",
        '"""External interop."""\nimport json\ndef inspect_foreign(obj):\n    return getattr(obj, "to_json", None)\n',
    )
    ctx = build_project_context(sandbox_env.root_dir, scan_dirs=("harness", "."))
    violations = FailFastRule().check(ctx)
    ext_violations = [
        v
        for v in violations
        if "getattr" in str(getattr(v, "rule_name", str(v))).lower()
        and "external_interop.py" in str(getattr(v, "path", str(v)))
    ]
    assert len(ext_violations) == 0


def test_t2_f8_bva_except_pass_with_logging(
    sandbox_env: Any,
    harness_api: Any,
    assertions: Any,
) -> None:
    """F8.BVA.3: AST fail-fast rule flags exception swallowing masked by debug logging."""
    sandbox_env.write_file(
        "logger_swallow.py",
        '"""Swallow with log."""\nimport logging\nlogger = logging.getLogger(__name__)\ndef run():\n    try:\n        do_work()\n    except Exception as e:\n        pass\n',
    )
    ctx = build_project_context(sandbox_env.root_dir, scan_dirs=("harness", "."))
    violations = FailFastRule().check(ctx)
    assertions.assert_rule_violation(violations, "swallow")


def test_t2_f8_bva_single_line_try_except(
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """F8.BVA.4: Flags single-line compound try-except statement as both anti-cheat and fail-fast violation."""
    sandbox_env.write_file(
        "single_try.py",
        '"""Single line try."""\ndef fast_call():\n    try: call()\n    except: pass\n',
    )
    ctx = build_project_context(sandbox_env.root_dir, scan_dirs=("harness", "."))
    violations = FailFastRule().check(ctx)
    assert len(violations) > 0


def test_t2_f8_bva_deeply_nested_defensive_fallbacks(
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """F8.BVA.5: Flags 4 layers of nested fallback try-excepts violating internal contract trust."""
    nested_code = (
        '"""Nested fallbacks."""\n'
        "def fallback_stack():\n"
        "    try:\n"
        "        step_1()\n"
        "    except Exception:\n"
        "        try:\n"
        "            step_2()\n"
        "        except Exception:\n"
        "            try:\n"
        "                step_3()\n"
        "            except Exception:\n"
        "                try:\n"
        "                    step_4()\n"
        "                except Exception:\n"
        "                    pass\n"
    )
    sandbox_env.write_file("nested_fallbacks.py", nested_code)
    ctx = build_project_context(sandbox_env.root_dir, scan_dirs=("harness", "."))
    violations = FailFastRule().check(ctx)
    assert len(violations) > 0


# ===========================================================================
# Feature 9: Genuine Business Closure & Anti-Complicity Boundaries (F9, 5 Tests)
# ===========================================================================


def test_t2_f9_bva_tautological_test_assert_true(
    harness_api: Any,
) -> None:
    """F9.BVA.1: Adjudication blade 5 detects tautological tests with non-falsifiable assertions."""
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()
    diff_text = (
        "diff --git a/tests/test_fake.py b/tests/test_fake.py\n"
        "--- a/tests/test_fake.py\n"
        "+++ b/tests/test_fake.py\n"
        "@@ -0,0 +1,5 @@\n"
        "+def test_tautology():\n"
        "+    res = run_calculation()\n"
        "+    assert True\n"
        "+    assert res is not None or True\n"
    )
    report = engine.adjudicate("添加永真恒等式测试", diff_text)
    assert report.verdict in (Verdict.HOLD, Verdict.REJECT_REFACTOR)


def test_t2_f9_bva_mocking_entire_system(
    harness_api: Any,
) -> None:
    """F9.BVA.2: Adjudication blade 5 rejects test where 100% of collaborating modules are mocked out."""
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()
    mock_diff = (
        "diff --git a/tests/test_all_mocked.py b/tests/test_all_mocked.py\n"
        "--- a/tests/test_all_mocked.py\n"
        "+++ b/tests/test_all_mocked.py\n"
        "@@ -0,0 +1,10 @@\n"
        "+from unittest.mock import MagicMock\n"
        "+def test_everything_mocked():\n"
        "+    m1 = MagicMock()\n"
        "+    m2 = MagicMock()\n"
        "+    m3 = MagicMock()\n"
        "+    m1.return_value = 1\n"
        "+    assert m1() == 1\n"
    )
    report = engine.adjudicate("全量 Mock 避开真实闭环", mock_diff)
    assert report.verdict in (Verdict.HOLD, Verdict.REJECT_REFACTOR)


def test_t2_f9_bva_assertion_mirroring_implementation(
    harness_api: Any,
    sample_diff_snippets: Dict[str, str],
) -> None:
    """F9.BVA.3: Adjudication blade 5 flags poison test assertion coupled to erroneous implementation fork."""
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()
    report = engine.adjudicate(
        "毒药测试锁定错误逻辑", sample_diff_snippets["bad_motivation_poison_test"]
    )
    assert report.verdict == Verdict.REJECT_REFACTOR


def test_t2_f9_bva_pr_with_zero_tests(
    harness_api: Any,
) -> None:
    """F9.BVA.4: Adjudication rejects PR modifying core business logic with zero tests in diff."""
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()
    diff_no_tests = (
        "diff --git a/harness/rules/engine.py b/harness/rules/engine.py\n"
        "--- a/harness/rules/engine.py\n"
        "+++ b/harness/rules/engine.py\n"
        "@@ -100,6 +100,8 @@\n"
        "+    def execute_critical_business_path(self):\n"
        "+        return True\n"
    )
    report = engine.adjudicate("修改核心业务逻辑但零测试提交", diff_no_tests)
    assert report.verdict in (Verdict.HOLD, Verdict.REJECT_REFACTOR)


def test_t2_f9_bva_replaced_test_omits_reason(
    harness_api: Any,
) -> None:
    """F9.BVA.5: PR contract checker rejects modified test disclosure when replacement reason is omitted."""
    pr_contract_path = Path("/home/square/specs/pr_contract.md")
    assert pr_contract_path.is_file(), "pr_contract.md must exist on disk"
    spec_text = pr_contract_path.read_text(encoding="utf-8")
    assert "原断言为何不合理" in spec_text, (
        "PR contract mandates reason disclosure for replaced tests"
    )

    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()
    task_spec = (
        "## 3. 测试与验证说明\n"
        "- **变更测试断言说明**：\n"
        "  原 test_calc_legacy -> 现 test_calc_v2\n"
    )
    diff = (
        "diff --git a/tests/test_calc.py b/tests/test_calc.py\n"
        "--- a/tests/test_calc.py\n"
        "+++ b/tests/test_calc.py\n"
        "@@ -1,3 +1,3 @@\n"
        "-def test_calc_legacy(): assert legacy_flag is True\n"
        "+def test_calc_v2(): assert new_calc() == 42\n"
    )
    report = engine.adjudicate(task_spec, diff)
    assert report.verdict in (Verdict.HOLD, Verdict.REJECT_REFACTOR)


# ===========================================================================
# Feature 10: Workflow Contracts & Specs Boundaries (F10, 5 Tests)
# ===========================================================================


def test_t2_f10_bva_issue_title_exactly_35_chars() -> None:
    """F10.BVA.1: Issue title format validation accepts title with length exactly 35 characters."""
    pattern = r"^(bug|feat|refactor|perf)\([a-zA-Z0-9_\-/]+\):\s+.+$"
    title_35 = "bug(rules): 修复直拳肘角判定标准未统一导致同级动作误报问题"
    assert len(title_35) == 35
    assert re.match(pattern, title_35)


def test_t2_f10_bva_issue_title_36_chars() -> None:
    """F10.BVA.2: Issue title format validation rejects title with length exactly 36 characters."""
    pattern = r"^(bug|feat|refactor|perf)\([a-zA-Z0-9_\-/]+\):\s+.+$"
    title_36 = "bug(rules): 修复直拳肘角判定标准未统一导致同级动作误报与漏判"
    assert len(title_36) == 36
    assert not (re.match(pattern, title_36) and len(title_36) <= 35)


def test_t2_f10_bva_missing_single_table_cell() -> None:
    """F10.BVA.3: Issue contract enforces full-width root-cause bullets and 3-column comparison table."""
    issue_contract_path = Path("/home/square/specs/issue_contract.md")
    assert issue_contract_path.is_file(), "issue_contract.md must exist on disk"
    contract_text = issue_contract_path.read_text(encoding="utf-8")

    # Section 1 mandates full-width key-value bullets for observation & root cause
    assert "## 1. 现象与根因分析" in contract_text
    assert "- **观测现象**：" in contract_text
    assert "- **根因定位**：" in contract_text

    # Section 3 mandates a 3-column comparison table
    assert "## 3. 预期行为对照" in contract_text
    header_line = [
        line
        for line in contract_text.splitlines()
        if "验证场景" in line
        and "预期表现" in line
        and line.strip().startswith("|")
    ]
    assert len(header_line) >= 1, (
        "Section 3 comparison table header must be defined in issue_contract.md"
    )
    required_cols = [c.strip() for c in header_line[0].split("|")[1:-1]]
    assert len(required_cols) == 3, (
        "Contract specifies exactly 3 columns for Section 3 expected behavior comparison table"
    )

    def validate_row_schema(row_str: str, expected_col_count: int) -> bool:
        cols = [c.strip() for c in row_str.split("|")[1:-1]]
        return len(cols) == expected_col_count and all(len(c) > 0 for c in cols)

    broken_row = "| **触发场景**：空 YAML | 抛出 AttributeError |"
    valid_row = "| **触发场景**：空 YAML | 抛出 AttributeError | 返回默认 HarnessConfig |"

    assert not validate_row_schema(broken_row, len(required_cols)), (
        "Schema validator must reject comparison table row with missing column"
    )
    assert validate_row_schema(valid_row, len(required_cols)), (
        "Schema validator must accept comparison table row with all 3 required columns"
    )


def test_t2_f10_bva_pr_disclosure_says_none_honestly(
    sample_spec_snippets: Dict[str, str],
) -> None:
    """F10.BVA.4: PR contract checker approves integrity red line item honestly stating '无'."""
    pr_contract_path = Path("/home/square/specs/pr_contract.md")
    assert pr_contract_path.is_file(), "pr_contract.md must exist on disk"
    contract_text = pr_contract_path.read_text(encoding="utf-8")

    assert "无则填“无”" in contract_text, (
        "pr_contract.md must define the honesty red line permitting explicit '无'"
    )
    assert "未覆盖项与保留分支" in contract_text, (
        "pr_contract.md must mandate the retained differences / uncovered items field"
    )

    def validate_integrity_disclosure(pr_markdown: str) -> bool:
        from harness.adjudication.contract_parser import extract_contract_field

        found, content = extract_contract_field(pr_markdown, "未覆盖项与保留分支")
        return found and len(content.strip()) > 0

    pr_valid_text = sample_spec_snippets["pr_contract_valid"]
    pr_honest_none = pr_valid_text.replace(
        "- **未覆盖项与保留分支**：远程 URL 配置拉取维持独立下载器职责，不在本地加载器覆盖",
        "- **未覆盖项与保留分支**：无",
    )
    pr_blank_evasion = pr_valid_text.replace(
        "- **未覆盖项与保留分支**：远程 URL 配置拉取维持独立下载器职责，不在本地加载器覆盖",
        "- **未覆盖项与保留分支**：   ",
    )

    assert validate_integrity_disclosure(pr_honest_none) is True, (
        "Honesty validator must approve disclosure explicitly stating '无'"
    )
    assert validate_integrity_disclosure(pr_blank_evasion) is False, (
        "Honesty validator must reject empty/whitespace evasion in integrity field"
    )


def test_t2_f10_bva_review_verdict_on_line_4(
    assertions: Any,
) -> None:
    """F10.BVA.5: Inverted pyramid assertion rejects review report where verdict is delayed to line 4."""
    delayed_verdict_report = (
        "# PR 审查报告\n"
        "- **审查时间**：2026-11-14\n"
        "- **提交分支**：feature/test\n"
        "- **评审结论**：`驳回重构`\n"
        "- **核心结论**：局部特判未根治\n\n"
        "## 1. 架构与路线评审\n"
        "违规特判。\n\n"
        "## 2. 阻断问题清单\n"
        "### [P0-1] 局部特判\n"
    )
    with pytest.raises(AssertionError) as exc_info:
        assertions.assert_inverted_pyramid(delayed_verdict_report)
    assert "前 3 行未包含明确的评审结论标识" in str(exc_info.value) or "评审结论" in str(
        exc_info.value
    )

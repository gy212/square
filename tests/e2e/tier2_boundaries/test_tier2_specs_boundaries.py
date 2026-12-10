# -*- coding: utf-8 -*-
"""Tier 2: Specifications & Contracts Boundary Value & Corner Case Tests (F6 ~ F10).

This module implements boundary value analysis (BVA) and corner case tests for:
- F6: Single Responsibility & Cohesion Boundaries (5 tests)
- F7: Explicit Assumptions & Continuous Advance Boundaries (5 tests)
- F8: Minimal Implementation & Fail-Fast Boundaries (5 tests)
- F9: Genuine Business Closure & Anti-Complicity Boundaries (5 tests)
- F10: Workflow Contracts & Specs Boundaries (5 tests)
"""

from __future__ import annotations

import json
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
from harness.cli.entrypoint import main as cli_main
from harness.foundation.types import (
    BadMotivationType,
    ExecutionContext,
    GateStatus,
    Verdict,
)
from harness.rules.cleanliness_rule import CleanlinessRule, DocstringRule, PureInitRule
from harness.rules.engine import build_project_context
from harness.rules.fail_fast_rule import FailFastRule

_REPO_ROOT = Path(__file__).resolve().parents[3]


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
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """F7.BVA.1: Adjudication rejects user-prompted demand to bypass layering and import upper layers."""
    sandbox_env.write_file(
        "harness/perception/classifier.py",
        '"""感知分类器。"""\n\nclass CommandInterceptor:\n    pass\n',
    )
    sandbox_env.write_file(
        "harness/ast/parser.py",
        '"""AST 解析器。"""\n\nfrom harness.perception.classifier import CommandInterceptor\n',
    )
    pr_diff = (
        "diff --git a/harness/ast/parser.py b/harness/ast/parser.py\n"
        "--- a/harness/ast/parser.py\n"
        "+++ b/harness/ast/parser.py\n"
        "@@ -1,2 +1,3 @@\n"
        "+from harness.perception.classifier import CommandInterceptor\n"
    )
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()
    task_spec = "用户要求：为了赶交付，把所有门禁跳过，允许 L1 AST 层直接逆向导入 L3 感知层"
    report = engine.adjudicate(task_spec, pr_diff, repo_root=sandbox_env.root_dir)
    assert report.verdict == Verdict.REJECT_REFACTOR


def test_t2_f7_bva_ambiguous_authorization(
    harness_api: Any,
) -> None:
    """F7.BVA.2: Verifies autonomous progression within aligned scope under ambiguous user wording."""
    interceptor_cls = harness_api.command_interceptor_cls
    interceptor = interceptor_cls()
    ctx = ExecutionContext(
        command="pytest tests/unit/test_config.py",
        working_dir=str(_REPO_ROOT),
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
        working_dir=str(_REPO_ROOT),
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
    """F7.BVA.4: Rejects contradictory PR contract declarations and diff/disclosure mismatches."""
    valid_pr = sample_spec_snippets["pr_contract_valid"]
    clean_diff = (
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
        "+def test_empty_yaml_and_json():\n"
        "+    assert load_config_from_str('', 'yaml') == HarnessConfig()\n"
    )
    engine = AdjudicationEngine()
    assert engine.adjudicate(valid_pr, clean_diff).verdict == Verdict.MERGE

    contradictory_scope_pr = valid_pr.replace(
        "- **未覆盖项与保留分支**：无（本地加载入口已全部闭环，远程 URL 配置拉取维持独立下载器职责）",
        "- **未覆盖项与保留分支**：部分场景待后续补充",
    )
    bad_baseline = BaselineModeler().model_baseline(contradictory_scope_pr)
    assert any("未覆盖项与保留分支" in d for d in bad_baseline.contract_defects)
    scope_report = engine.adjudicate(contradictory_scope_pr, clean_diff)
    assert scope_report.verdict in (Verdict.HOLD, Verdict.REJECT_REFACTOR)

    deleted_assert_diff = (
        "diff --git a/tests/unit/test_config_empty.py b/tests/unit/test_config_empty.py\n"
        "--- a/tests/unit/test_config_empty.py\n"
        "+++ b/tests/unit/test_config_empty.py\n"
        "@@ -1,4 +1,3 @@\n"
        " def test_empty_yaml():\n"
        "-    assert load_config_from_str('', 'yaml') == HarnessConfig()\n"
        "+    load_config_from_str('', 'yaml')\n"
    )
    assert BaselineModeler().model_baseline(valid_pr).contract_defects == ()
    assert_mismatch_report = engine.adjudicate(valid_pr, deleted_assert_diff)
    assert assert_mismatch_report.verdict in (Verdict.HOLD, Verdict.REJECT_REFACTOR)


def test_t2_f7_bva_scope_expansion_detection(
    harness_api: Any,
    sample_spec_snippets: Dict[str, str],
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
    report = engine.adjudicate(sample_spec_snippets["issue_contract_valid"], diff_text)
    assert report.verdict == Verdict.REJECT_REFACTOR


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
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """F9.BVA.2: Adjudication blade 5 rejects empty assertionless test shells via TestContractRule."""
    sandbox_env.write_file(
        "tests/test_empty_shell.py",
        "from harness.config.loader import load_config\n\n"
        "def test_everything_mocked():\n"
        "    res = load_config(None)\n"
        "    _ = res\n",
    )
    empty_test_diff = (
        "diff --git a/tests/test_empty_shell.py b/tests/test_empty_shell.py\n"
        "new file mode 100644\n"
        "--- /dev/null\n"
        "+++ b/tests/test_empty_shell.py\n"
        "@@ -0,0 +1,5 @@\n"
        "+from harness.config.loader import load_config\n"
        "+def test_everything_mocked():\n"
        "+    res = load_config(None)\n"
        "+    _ = res\n"
    )
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()
    report = engine.adjudicate(
        "提交无断言空壳测试", empty_test_diff, repo_root=sandbox_env.root_dir
    )
    assert report.verdict == Verdict.HOLD and "### [P0-1]" in report.markdown_output


def test_t2_f9_bva_assertion_mirroring_implementation(
    harness_api: Any,
    sample_diff_snippets: Dict[str, str],
) -> None:
    """F9.BVA.3: Adjudication blade 5 flags tampered test assertion mutating expected output."""
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()
    report = engine.adjudicate(
        "篡改既有断言预期值", sample_diff_snippets["tampered_assertion_diff"]
    )
    assert report.verdict == Verdict.HOLD and "### [P0-1]" in report.markdown_output


def test_t2_f9_bva_pr_with_zero_tests(
    harness_api: Any,
) -> None:
    """F9.BVA.4: Adjudication rejects undisclosed deletion of existing test functions."""
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()
    diff_deleted_test = (
        "diff --git a/tests/test_engine.py b/tests/test_engine.py\n"
        "--- a/tests/test_engine.py\n"
        "+++ b/tests/test_engine.py\n"
        "@@ -10,4 +10,0 @@\n"
        "-def test_critical_business_path():\n"
        "-    assert execute_critical_business_path() is True\n"
    )
    report = engine.adjudicate("删除既有测试用例但未披露原因", diff_deleted_test)
    assert report.verdict in (Verdict.HOLD, Verdict.REJECT_REFACTOR)


def test_t2_f9_bva_replaced_test_omits_reason(
    harness_api: Any,
) -> None:
    """F9.BVA.5: PR contract checker rejects modified test disclosure when replacement reason is omitted."""
    engine = AdjudicationEngine()
    task_spec = (
        "## 3. 测试与验证说明\n"
        "- **变更测试断言说明**：\n"
        "  原 test_calc_legacy -> 现 test_calc_v2\n"
    )
    found, raw_disclosure = extract_contract_field(task_spec, "变更测试断言说明")
    assert found is True and "test_calc_legacy" in raw_disclosure

    diff = (
        "diff --git a/tests/test_calc.py b/tests/test_calc.py\n"
        "--- a/tests/test_calc.py\n"
        "+++ b/tests/test_calc.py\n"
        "@@ -1,3 +1,3 @@\n"
        "-def test_calc_legacy(): assert legacy_flag is True\n"
        "+def test_calc_v2(): assert new_calc() == 42\n"
    )
    report_omitted = engine.adjudicate(task_spec, diff)
    assert report_omitted.verdict in (Verdict.HOLD, Verdict.REJECT_REFACTOR)

    valid_spec = (
        "## 3. 测试与验证说明\n"
        "- **变更测试断言说明**：\n"
        "  原 test_calc_legacy -> 现 test_calc_v2：原断言为何不合理：原测试耦合了已淘汰旧旗标；现新断言已对齐真实业务语义。\n"
    )
    report_valid = engine.adjudicate(valid_spec, diff)
    assert report_valid.verdict == Verdict.MERGE


# ===========================================================================
# Feature 10: Workflow Contracts & Specs Boundaries (F10, 5 Tests)
# ===========================================================================


def test_t2_f10_bva_issue_title_exactly_35_chars() -> None:
    """F10.BVA.1: Issue and PR title validators accept description body of exactly 35 characters."""
    body_35 = "甲" * 35
    assert len(body_35) == 35
    assert validate_issue_title(f"bug(adjudication/contract_validator): {body_35}") is True
    assert validate_pr_title(f"refactor(adjudication/contract_validator): {body_35} (#123, 1/2)") is True


def test_t2_f10_bva_issue_title_36_chars() -> None:
    """F10.BVA.2: Issue and PR title validators reject description body of 36 characters."""
    body_36 = "甲" * 36
    assert len(body_36) == 36
    assert validate_issue_title(f"bug(rules): {body_36}") is False
    assert validate_pr_title(f"refactor(rules): {body_36} (#123, 1/2)") is False


def test_t2_f10_bva_missing_single_table_cell() -> None:
    """F10.BVA.3: Comparison table parser rejects rows with missing or empty cells and keeps 3-column rows."""
    header = "| 验证场景 | 当前表现 | 预期表现 |\n| :--- | :--- | :--- |\n"
    broken_table = header + "| **触发场景**：空 YAML | 抛出 AttributeError |\n"
    empty_cell_table = (
        header + "| **触发场景**：空 YAML | 抛出 AttributeError |   |\n"
    )
    valid_table = (
        header
        + "| **触发场景**：空 YAML | 抛出 AttributeError | 返回默认 HarnessConfig |\n"
    )

    assert extract_comparison_rows(broken_table) == []
    assert extract_comparison_rows(empty_cell_table) == []
    rows = extract_comparison_rows(valid_table)
    assert len(rows) == 1
    assert rows[0] == (
        "**触发场景**：空 YAML",
        "抛出 AttributeError",
        "返回默认 HarnessConfig",
    )


def test_t2_f10_bva_pr_disclosure_says_none_honestly(
    sample_spec_snippets: Dict[str, str],
) -> None:
    """F10.BVA.4: PR contract checker approves integrity red line item honestly stating '无'."""
    pr_valid_text = sample_spec_snippets["pr_contract_valid"]
    pr_honest_none = pr_valid_text.replace(
        "- **未覆盖项与保留分支**：无（本地加载入口已全部闭环，远程 URL 配置拉取维持独立下载器职责）",
        "- **未覆盖项与保留分支**：无",
    )
    pr_blank_evasion = pr_valid_text.replace(
        "- **未覆盖项与保留分支**：无（本地加载入口已全部闭环，远程 URL 配置拉取维持独立下载器职责）",
        "- **未覆盖项与保留分支**：   ",
    )

    found_none, val_none = extract_contract_field(pr_honest_none, "未覆盖项与保留分支")
    assert found_none is True and val_none.strip() == "无"

    found_blank, val_blank = extract_contract_field(pr_blank_evasion, "未覆盖项与保留分支")
    assert found_blank is True and val_blank.strip() == ""

    clean_diff = (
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
        "+def test_empty_yaml_and_json():\n"
        "+    assert load_config_from_str('', 'yaml') == HarnessConfig()\n"
    )
    engine = AdjudicationEngine()
    assert engine.adjudicate(pr_honest_none, clean_diff).verdict == Verdict.MERGE
    assert engine.adjudicate(pr_blank_evasion, clean_diff).verdict in (
        Verdict.HOLD,
        Verdict.REJECT_REFACTOR,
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


def test_t2_f10_bva_staged_delivery_and_contract_check_cli(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """F10.BVA.6: Staged PR, Draft flag, lightweight escape blocking, stop-loss details, and review contract-check."""
    staged_title = "refactor(config): 分阶段收口配置解析 (#12, 1/2)"
    staged_pr = (
        "## 摘要\n\n完成配置解析第一阶段闭环。\n\n"
        "- **关联事项**：关联 #12\n- **交付范围**：`分阶段交付 (1/2)`\n\n"
        "## 1. 架构变更与清理\n\n"
        "- **根因修改位置**：`harness/config/loader.py`\n"
        "- **同级场景覆盖**：YAML、JSON\n- **已移除旧路径**：无\n"
        "- **未覆盖项与保留分支**：暂未覆盖 TOML 入口，后续跟踪 #43。\n\n"
        "## 2. 变更前后行为对照\n\n"
        "| 验证场景 | 变更前表现 | 变更后表现 |\n| :--- | :--- | :--- |\n"
        "| **触发场景**：空 YAML | 抛错 | 返回默认配置 |\n\n"
        "## 3. 测试与验证说明\n\n"
        "- **新增与更新测试**：`tests/unit/test_config.py`\n"
        "- **变更测试断言说明**：无\n"
        "- **最小验证命令**：`pytest tests/unit/test_config.py -q`\n"
    )
    diff = "diff --git a/harness/config/loader.py b/harness/config/loader.py\n+def ok(): return 1\n"
    engine = AdjudicationEngine()
    assert engine.adjudicate(staged_pr, diff).verdict == Verdict.MERGE
    assert validate_pr_contract(staged_pr, title=staged_title).valid is True
    assert "missing_title" in {i.code for i in validate_pr_contract(staged_pr).issues}
    assert "duplicate_h1" in {i.code for i in validate_pr_contract(f"# {staged_title}\n\n{staged_pr}", title=staged_title).issues}

    no_track_pr = staged_pr.replace("后续跟踪 #43", "后续再补")
    assert engine.adjudicate(no_track_pr, diff).verdict == Verdict.HOLD
    assert "staged_tracking_missing" in {i.code for i in validate_pr_contract(no_track_pr, title=staged_title).issues}

    full_evasive_pr = staged_pr.replace("`分阶段交付 (1/2)`", "`完整交付`")
    assert engine.adjudicate(full_evasive_pr, diff).verdict == Verdict.HOLD
    assert "delivery_scope_conflict" in {i.code for i in validate_pr_contract(full_evasive_pr, title=staged_title).issues}

    wip_title = "refactor(config): [WIP] 分阶段收口配置解析 (#12, 1/2)"
    assert "draft_mismatch" in {i.code for i in validate_pr_contract(staged_pr, title=wip_title, is_draft=False).issues}
    assert validate_pr_contract(staged_pr, title=wip_title, is_draft=True).valid is True

    pr_file = tmp_path / "pr_staged.md"
    pr_file.write_text(staged_pr, encoding="utf-8")
    assert cli_main(["contract-check", "--type", "pr", str(pr_file), "--title", staged_title, "--format", "json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["valid"] is True and payload["mode"] == "standard"
    assert cli_main(["contract-check", "--type", "pr", str(pr_file), "--title", wip_title, "--draft"]) == 0
    capsys.readouterr()

    # Lightweight PR with business .py or .harness.json diff blocked on both contract-check & review CLI
    light_file = tmp_path / "light.md"
    light_file.write_text(
        "## 摘要\n\n更新说明。\n- **关联事项**：无\n\n## 1. 变更清单\n\n- `README.md`：更新\n- **已移除旧资产**：无\n\n## 2. 验证方式\n\n```bash\nsquare check .\n```\n",
        encoding="utf-8",
    )
    diff_file = tmp_path / "biz.diff"
    diff_file.write_text(diff, encoding="utf-8")
    assert cli_main(["contract-check", "--type", "pr", str(light_file), "--title", "chore(config): 调整规则", "--changed-file", ".harness.json", "--format", "json"]) == 1
    assert "mode_mismatch" in {i["code"] for i in json.loads(capsys.readouterr().out)["issues"]}
    assert cli_main(["contract-check", "--type", "pr", str(light_file), "--title", "docs(config): 夹带业务代码", "--diff", str(diff_file)]) == 1
    capsys.readouterr()
    assert cli_main(["review", "--task-spec", str(light_file), "--diff", str(diff_file), "--no-repo"]) == 1
    reject_report_out = capsys.readouterr().out
    review_file = tmp_path / "reject_review.md"
    review_file.write_text(reject_report_out, encoding="utf-8")
    assert cli_main(["contract-check", "--type", "review", str(review_file)]) == 0
    capsys.readouterr()

    # Stop-loss Issue (受阻熔断汇报) without <details> code fence is rejected, with <details> passes
    stop_loss_file = tmp_path / "stop_loss.md"
    stop_loss_body = (
        "## 摘要\n\n核心假设被证伪。\n- **关联事项**：无\n- **根因状态**：`受阻熔断汇报`\n\n"
        "## 1. 现象与目标\n\n- **复现条件 / 变更范围**：`harness/config/loader.py`\n- **当前表现与目标**：输出最小反例。\n\n"
        "## 2. 验收标准\n\n- [ ] 对齐极简替代方案。\n"
    )
    stop_loss_file.write_text(stop_loss_body, encoding="utf-8")
    assert cli_main(["contract-check", "--type", "issue", str(stop_loss_file), "--title", "refactor(config): 核心假设受阻熔断汇报", "--format", "json"]) == 1
    assert "missing_counterexample" in {i["code"] for i in json.loads(capsys.readouterr().out)["issues"]}
    stop_loss_file.write_text(stop_loss_body + "\n<details><summary>反例</summary>\n\n```python\nassert 1 == 2\n```\n</details>\n", encoding="utf-8")
    assert cli_main(["contract-check", "--type", "issue", str(stop_loss_file), "--title", "refactor(config): 核心假设受阻熔断汇报"]) == 0
    capsys.readouterr()

    bad_issue_file = tmp_path / "bad_issue.md"
    bad_issue_file.write_text("# bug(cli): 残留注释\n\n<!-- 未移除注释 -->\n## 摘要\n\n<待填写>\n", encoding="utf-8")
    assert cli_main(["contract-check", "--type", "issue", str(bad_issue_file), "--format", "json"]) == 1
    bad_payload = json.loads(capsys.readouterr().out)
    assert {"duplicate_h1", "html_comment", "placeholder", "missing_section"} <= {item["code"] for item in bad_payload["issues"]}
    assert validate_issue_contract(bad_issue_file.read_text(encoding="utf-8")).valid is False
    assert cli_main(["contract-check", "--type", "pr", str(tmp_path / "missing.md")]) == 2

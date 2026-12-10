"""Regression suite restoring removed adjudication tests and verifying wave-2 fixes."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from harness.adjudication.baseline_modeler import (
    AdjudicationEngine,
    BaselineModeler,
    CounterfactualBaseline,
)
from harness.adjudication.contract_parser import (
    extract_comparison_rows,
    extract_contract_field,
    is_template_placeholder,
    strip_contract_field,
    strip_inline_code_spans,
    validate_issue_title,
    validate_pr_title,
)
from harness.adjudication.contract_validator import (
    is_lightweight_eligible_paths,
    validate_issue_contract,
    validate_pr_contract,
)
from harness.adjudication.diff_inspector import (
    analyze_test_diff,
    extract_deleted_files,
    extract_deleted_python_symbols,
    extract_renamed_source_files,
    parse_diff_header_paths,
    split_diff_blocks,
)
from harness.adjudication.formatter import InvertedPyramidFormatter
from harness.adjudication.repo_audit import collect_repo_audit_facts
from harness.adjudication.surgical_blades import SurgicalBladesEvaluator
from harness.config.schema import ReviewConfig, RuleConfig
from harness.foundation.types import BladeResult, BladeType, Verdict


def _write_file(root: Path, rel_path: str, content: str) -> Path:
    """Create a file under root with parent directories."""
    target = root / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return target


class TestRestoredAssertionAndContractRegressions:
    """Restored P1-11 regression tests for test tampering, scopes, titles, and formatter."""

    @pytest.mark.parametrize(
        ("del_line", "add_line"),
        [
            ("-    assert result == 42", "+    assert result != 42"),
            ("-    assert item in items", "+    assert item not in items"),
            ("-    assert res is target", "+    assert res is not target"),
            ("-    assert ok", "+    assert not ok"),
            ("-    assert fn_old(1) == 42", "+    assert fn_new(1) == 42"),
        ],
    )
    def test_assertion_operator_polarity_and_lhs_tampering_rejected(
        self, del_line: str, add_line: str
    ) -> None:
        diff = (
            "diff --git a/tests/unit/test_ops.py b/tests/unit/test_ops.py\n"
            "--- a/tests/unit/test_ops.py\n+++ b/tests/unit/test_ops.py\n"
            "@@ -1,3 +1,3 @@\n"
            " def test_case():\n"
            f"{del_line}\n"
            f"{add_line}\n"
        )
        none_spec = "## 3. 测试与验证说明\n\n- **变更测试断言说明**：无\n"
        rep = AdjudicationEngine().adjudicate(none_spec, diff)
        assert rep.verdict == Verdict.HOLD and "### [P0-1]" in rep.markdown_output
        blade5 = next(b for b in rep.blade_evaluations if b.blade == BladeType.INDEPENDENT_VERIFICATION)
        assert blade5.passed is False and blade5.severity == "P0" and blade5.is_macro_route is False

    def test_nested_helper_preserves_test_scope_and_blocks_cross_test_offset(self) -> None:
        diff = (
            "diff --git a/tests/unit/test_nested.py b/tests/unit/test_nested.py\n"
            "--- a/tests/unit/test_nested.py\n+++ b/tests/unit/test_nested.py\n"
            "@@ -1,6 +1,8 @@\n"
            " def test_a():\n"
            "     def helper():\n"
            "         return 1\n"
            "-    assert helper() == 1\n"
            "+    _ = helper()\n"
            " def test_b():\n"
            "+    assert compute(2) == 2\n"
            "+    assert compute(3) == 3\n"
        )
        summary = analyze_test_diff(split_diff_blocks(diff))
        assert summary.modified_tests == frozenset({"test_a"})
        assert summary.has_unpreserved_deleted_assert is True

        none_spec = "## 3. 测试与验证说明\n\n- **变更测试断言说明**：无\n"
        res = AdjudicationEngine().adjudicate(none_spec, diff)
        assert res.verdict in (Verdict.HOLD, Verdict.REJECT_REFACTOR)

        identical_move_diff = (
            "diff --git a/tests/unit/test_nested.py b/tests/unit/test_nested.py\n"
            "--- a/tests/unit/test_nested.py\n+++ b/tests/unit/test_nested.py\n"
            "@@ -1,2 +1,3 @@\n"
            " def test_a():\n"
            "-    assert helper() == 1  # old\n"
            "+    if True:\n"
            "+        assert helper() == 1  # reformatted\n"
        )
        assert AdjudicationEngine().adjudicate(none_spec, identical_move_diff).verdict == Verdict.MERGE

    def test_class_qualified_assertions_and_raises_deletion_require_disclosure(self) -> None:
        engine = AdjudicationEngine()
        none_spec = "## 3. 测试与验证说明\n\n- **变更测试断言说明**：无\n"
        cross_class_diff = (
            "diff --git a/tests/unit/test_classes.py b/tests/unit/test_classes.py\n"
            "--- a/tests/unit/test_classes.py\n+++ b/tests/unit/test_classes.py\n"
            "@@ -1,6 +1,6 @@\n"
            " class TestAlpha:\n"
            "     def test_value(self):\n"
            "-        assert calc(1) == 2\n"
            "+        calc(1)\n"
            " class TestBeta:\n"
            "     def test_value(self):\n"
            "+        assert calc(1) == 2\n"
        )
        assert engine.adjudicate(none_spec, cross_class_diff).verdict == Verdict.HOLD
        disclosed_class = "- **变更测试断言说明**：原 TestAlpha.test_value 断言耦合旧分支不合理，已对齐真实业务语义"
        assert engine.adjudicate(disclosed_class, cross_class_diff).verdict == Verdict.MERGE

        removed_raises_diff = (
            "diff --git a/tests/unit/test_exc.py b/tests/unit/test_exc.py\n"
            "--- a/tests/unit/test_exc.py\n+++ b/tests/unit/test_exc.py\n"
            "@@ -1,3 +1,2 @@\n"
            " def test_invalid_input():\n"
            "-    with pytest.raises(ValueError):\n"
            "-        parse_item('')\n"
            "+    parse_item('')\n"
        )
        assert engine.adjudicate(none_spec, removed_raises_diff).verdict == Verdict.HOLD

    def test_formatter_prefers_exact_unicode_diff_path_and_4th_file(self) -> None:
        multi_diff = (
            'diff --git "a/src/\\351\\205\\215\\347\\275\\256.py" "b/src/\\351\\205\\215\\347\\275\\256.py"\n'
            "@@ -1 +1 @@\n-a = 1\n+a = 2\n"
            "diff --git a/src/other.py b/src/other.py\n"
            "@@ -1 +1 @@\n-b = 1\n+b = 2\n"
            "diff --git a/src/third.py b/src/third.py\n"
            "@@ -1 +1 @@\n-c = 1\n+c = 2\n"
            "diff --git a/d_ui/view.py b/d_ui/view.py\n"
            "@@ -1 +1 @@\n-d = 1\n+d = 2\n"
        )
        blades = [
            BladeResult(
                blade=BladeType.ROOT_CAUSE,
                passed=False,
                score=0.0,
                observations=("需要修改src/配置.py。",),
                fatal_cause="[P0] 源头未闭环",
                remediation="在 src/配置.py 修正默认项",
                severity="P0",
            ),
            BladeResult(
                blade=BladeType.COMPLEXITY_ROI,
                passed=False,
                score=0.0,
                observations=("违规修改集中在 `d_ui/view.py`",),
                fatal_cause="[P0] 表现层兜底",
                remediation="回到源头",
                severity="P0",
            ),
        ]
        hold_report = InvertedPyramidFormatter().format(
            "task", multi_diff, None, blades, Verdict.HOLD, "源头未闭环"
        )
        assert "- **代码位置**：`src/配置.py`" in hold_report
        assert "`需要修改src/配置.py`" not in hold_report
        assert "- **代码位置**：`d_ui/view.py`" in hold_report

        reject_report = InvertedPyramidFormatter().format(
            "task", multi_diff, None, blades, Verdict.REJECT_REFACTOR, "源头未闭环"
        )
        assert "- **涉及路径**：`src/配置.py`、`d_ui/view.py`" in reject_report
        assert "## 2. 阻断问题清单" not in reject_report

        # Multiple bare line anchors on same file and short filename substring must not swallow paths
        bare_blades = [
            BladeResult(
                blade=BladeType.EVOLUTION_THOROUGHNESS,
                passed=False,
                score=0.0,
                observations=("见 `a.py` 与 pkg/extra.py:10，以及 pkg/caller.py:10 和 pkg/caller.py:25",),
                fatal_cause="[P0] 多处裸路径行号未清理",
                remediation="逐一迁移",
                severity="P0",
            )
        ]
        bare_report = InvertedPyramidFormatter().format(
            "task", multi_diff, None, bare_blades, Verdict.HOLD, "[P0] 多处裸路径行号未清理"
        )
        assert "- **代码位置**：`a.py`、`pkg/extra.py#L10`、`pkg/caller.py#L10`、`pkg/caller.py#L25`" in bare_report

    def test_pr_title_over_35_chars_and_contract_table_escapes(self) -> None:
        assert validate_pr_title("refactor(ast): `AST` 解析缓存统一归一") is True
        assert validate_pr_title("fix(rules): `TestContractRule` 放行星号解包断言") is True
        assert validate_pr_title("fix(rules): " + "甲" * 35 + " (#99, 1/2)") is True
        assert validate_pr_title("fix(rules): " + "甲" * 36 + " (#99, 1/2)") is False

        table_doc = (
            "## 2. 变更前后行为对照\n\n"
            "| 验证场景 | 变更前表现 | 变更后表现 |\n"
            "| :--- | :--- | :--- |\n"
            "| <简述触发场景> | <变更前表现> | <变更后表现> |\n"
            "| **触发场景**：传入 `<string>` | 误报路径异常 | 原样保留 <string> |\n"
            "| **同级场景**：末尾双反斜杠 | 截断 \\\\ | 保留 \\\\|\n"
        )
        rows = extract_comparison_rows(table_doc)
        assert len(rows) == 2
        assert "<string>" in rows[0][0] and "<string>" in rows[0][2]
        assert rows[1][2] == "保留 \\"

        pr_with_fence = (
            "## 3. 测试与验证说明\n\n"
            "- **最小验证命令**：\n  ```bash\n  # check pipe | comment\n  pytest tests/unit/test_config.py -q\n  ```\n"
        )
        found_cmd, cmd_val = extract_contract_field(pr_with_fence, "最小验证命令")
        assert found_cmd is True
        assert "# check pipe | comment" in cmd_val
        assert "pytest tests/unit/test_config.py -q" not in strip_contract_field(
            pr_with_fence, "最小验证命令"
        )

    def test_batch_disclosure_and_comment_tautology_regression(self) -> None:
        engine = AdjudicationEngine()
        batch_diff = (
            "diff --git a/tests/unit/test_batch.py b/tests/unit/test_batch.py\n"
            "@@ -1,8 +1,8 @@\n"
            " def test_1():\n-    assert f(1) == 1\n+    assert f(1) == 10\n"
            " def test_2():\n-    assert f(2) == 2\n+    assert f(2) == 20\n"
            " def test_3():\n-    assert f(3) == 3\n+    assert f(3) == 30\n"
            " def test_4():\n-    assert f(4) == 4\n+    assert f(4) == 40\n"
        )
        batch_ok = "- **变更测试断言说明**：原 test_1 等旧契约断言不合理，已批量对齐真实业务语义"
        batch_no_kw = "- **变更测试断言说明**：原 test_1 断言不合理，已对齐真实业务语义"
        assert engine.adjudicate(batch_ok, batch_diff).verdict == Verdict.MERGE
        batch_bad_rep = engine.adjudicate(batch_no_kw, batch_diff)
        assert batch_bad_rep.verdict == Verdict.HOLD and "### [P0-1]" in batch_bad_rep.markdown_output

        comment_diff = (
            "diff --git a/tests/unit/test_doc_note.py b/tests/unit/test_doc_note.py\n"
            "@@ -1,2 +1,4 @@\n"
            " def test_note():\n"
            "+    # Never write assert True or assert 1 == 1 in suites\n"
            "+    assert compute(2) == 4\n"
        )
        assert engine.adjudicate("- **变更测试断言说明**：无\n", comment_diff).verdict == Verdict.MERGE


class TestDiffDecodingReexportsAndRepoAuditRegressions:
    """Regressions for C-quoted paths, empty deletions, re-exports, cycles, and incomplete scans."""

    def test_single_side_quoted_header_unicode_rename_and_empty_file_deletion(self) -> None:
        parsed_single = parse_diff_header_paths(
            'diff --git a/my dir/old.py "b/my dir/\\346\\226\\260.py"'
        )
        assert parsed_single == ("my dir/old.py", "my dir/新.py")

        unicode_rename_diff = (
            'diff --git "a/pkg/\\346\\227\\247.py" "b/pkg/\\346\\226\\260.py"\n'
            "similarity index 100%\n"
            'rename from "pkg/\\346\\227\\247.py"\n'
            'rename to "pkg/\\346\\226\\260.py"\n'
        )
        assert extract_renamed_source_files(split_diff_blocks(unicode_rename_diff)) == ("pkg/旧.py",)

        empty_del_diff = (
            "diff --git a/legacy/empty_obsolete.py b/legacy/empty_obsolete.py\n"
            "deleted file mode 100644\n"
            "index e69de29..0000000\n"
        )
        blocks = split_diff_blocks(empty_del_diff)
        assert extract_deleted_files(blocks) == ("legacy/empty_obsolete.py",)

        issue_spec = (
            "## 摘要\n\n移除空废弃文件。\n\n"
            "- **目标公共层**：`legacy/empty_obsolete.py`\n"
            "- **同级影响范围**：无其他副本\n"
            "- **待移除旧路径**：`legacy/empty_obsolete.py`\n"
        )
        report = AdjudicationEngine().adjudicate(issue_spec, empty_del_diff)
        assert report.verdict == Verdict.MERGE

    def test_legal_reexport_passes_while_deleted_public_reexport_blocks(
        self, tmp_path: Path
    ) -> None:
        # Case A: billing.py moves def old_tax to tax.py and legally re-exports it -> MERGE
        repo_a = tmp_path / "repo_a"
        _write_file(repo_a, "pkg/__init__.py", "")
        _write_file(repo_a, "pkg/tax.py", '"""Tax."""\n\n\ndef old_tax(x: int) -> int:\n    return x\n')
        _write_file(
            repo_a,
            "pkg/billing.py",
            '"""Billing."""\n\nfrom pkg.tax import old_tax\n',
        )
        _write_file(
            repo_a,
            "pkg/api.py",
            '"""API."""\n\nfrom pkg.billing import old_tax\n\n\ndef run(x: int) -> int:\n    return old_tax(x)\n',
        )
        reexport_diff = (
            "diff --git a/pkg/billing.py b/pkg/billing.py\n"
            "--- a/pkg/billing.py\n+++ b/pkg/billing.py\n"
            "@@ -1,2 +1,2 @@\n"
            "-def old_tax(x: int) -> int:\n"
            "-    return x\n"
            "+from pkg.tax import old_tax\n"
        )
        engine = AdjudicationEngine(rule_config=RuleConfig(allowed_layers=()))
        assert engine.adjudicate("迁移计税实现并保持重导出兼容", reexport_diff, repo_root=repo_a).verdict == Verdict.MERGE

        # Case B: pkg/__init__.py deletes `from pkg.impl import old_fn` -> caller broken -> REJECT_REFACTOR
        repo_b = tmp_path / "repo_b"
        _write_file(repo_b, "pkg/__init__.py", '"""Package."""\n\nfrom pkg.impl import new_fn\n')
        _write_file(repo_b, "pkg/impl.py", '"""Impl."""\n\n\ndef new_fn() -> int:\n    return 2\n')
        _write_file(
            repo_b,
            "pkg/consumer.py",
            '"""Consumer."""\n\nfrom pkg import old_fn\n\n\ndef use() -> int:\n    return old_fn()\n',
        )
        del_reexport_diff = (
            "diff --git a/pkg/__init__.py b/pkg/__init__.py\n"
            "--- a/pkg/__init__.py\n+++ b/pkg/__init__.py\n"
            "@@ -1,2 +1,2 @@\n"
            "-from pkg.impl import old_fn\n"
            "+from pkg.impl import new_fn\n"
        )
        assert extract_deleted_python_symbols(split_diff_blocks(del_reexport_diff)) == (
            ("pkg/__init__.py", "old_fn"),
        )
        blocked = engine.adjudicate("删除包顶层旧重导出", del_reexport_diff, repo_root=repo_b)
        assert blocked.verdict == Verdict.HOLD
        assert "pkg/consumer.py:3" in blocked.fatal_cause
        assert "`pkg/consumer.py#L3`" in blocked.markdown_output

    def test_modified_caller_with_forgotten_residual_reference_is_caught(
        self, tmp_path: Path
    ) -> None:
        _write_file(tmp_path, "pkg/__init__.py", "")
        _write_file(
            tmp_path,
            "pkg/caller.py",
            '"""Caller."""\n\nimport pkg.old_mod\n\n\ndef other() -> int:\n    return 2\n',
        )
        diff = (
            "diff --git a/pkg/old_mod.py b/pkg/old_mod.py\n"
            "deleted file mode 100644\n"
            "--- a/pkg/old_mod.py\n"
            "+++ /dev/null\n"
            "@@ -1,1 +0,0 @@\n"
            "-X = 1\n"
            "diff --git a/pkg/caller.py b/pkg/caller.py\n"
            "--- a/pkg/caller.py\n+++ b/pkg/caller.py\n"
            "@@ -4,2 +4,2 @@\n"
            "-def other() -> int:\n-    return 1\n"
            "+def other() -> int:\n+    return 2\n"
        )
        engine = AdjudicationEngine(rule_config=RuleConfig(allowed_layers=()))
        report = engine.adjudicate("删除旧模块", diff, repo_root=tmp_path)
        assert report.verdict == Verdict.HOLD
        assert "pkg/caller.py:3" in report.fatal_cause
        assert "`pkg/caller.py#L3`" in report.markdown_output

    def test_incomplete_repo_scan_prevents_silent_merge_on_deletion(
        self, tmp_path: Path
    ) -> None:
        _write_file(tmp_path, "pkg/__init__.py", "")
        _write_file(tmp_path, "pkg/broken.py", "def bad(:\n    pass\n")
        diff = (
            "diff --git a/pkg/old_mod.py b/pkg/old_mod.py\n"
            "deleted file mode 100644\n"
            "--- a/pkg/old_mod.py\n"
            "+++ /dev/null\n"
            "@@ -1,1 +0,0 @@\n"
            "-def dead(): pass\n"
        )
        engine = AdjudicationEngine(rule_config=RuleConfig(allowed_layers=()))
        report = engine.adjudicate("删除旧模块", diff, repo_root=tmp_path)
        assert report.verdict == Verdict.HOLD
        assert "扫描不完整" in report.fatal_cause
        assert "pkg/broken.py" in report.prompt_bundle_markdown
        payload = json.loads(report.structured_payload_json)
        assert any("pkg/broken.py" in e for e in payload["repo_facts"]["scan_errors"])

    def test_import_cycles_incremental_filter_catches_non_anchor_member(
        self, tmp_path: Path
    ) -> None:
        _write_file(tmp_path, "pkg/__init__.py", "")
        _write_file(tmp_path, "pkg/alpha.py", '"""Alpha."""\n\nimport pkg.beta\n')
        _write_file(tmp_path, "pkg/beta.py", '"""Beta."""\n\nimport pkg.alpha\n')
        diff = (
            "diff --git a/pkg/beta.py b/pkg/beta.py\n"
            "--- a/pkg/beta.py\n+++ b/pkg/beta.py\n"
            "@@ -1,2 +1,3 @@\n"
            " import pkg.alpha\n"
            "+X = 1\n"
        )
        facts = collect_repo_audit_facts(
            tmp_path,
            split_diff_blocks(diff),
            rule_config=RuleConfig(allowed_layers=()),
        )
        assert any(v.rule_name == "import_cycles" for v in facts.incremental_violations)

        report = AdjudicationEngine(rule_config=RuleConfig(allowed_layers=())).adjudicate(
            "修改 beta", diff, repo_root=tmp_path
        )
        assert report.verdict == Verdict.REJECT_REFACTOR
        assert "import_cycles" in report.fatal_cause

    def test_lenient_blades_2_to_4_preserve_09_score_and_blade1_no_repo_msg(self) -> None:
        task_spec = (
            "## 摘要\n\n# 熔断停手\n\n"
            "- **同级影响范围**：无\n"
            "- **未覆盖项与保留分支**：暂未覆盖边缘情况\n"
        )
        baseline = CounterfactualBaseline(
            task_goal="熔断停手",
            problem_type="general",
            expected_layer="foundation",
            ideal_approach="源头修复",
            forbidden_shortcuts=(),
            sibling_scenarios=(),
            expected_removals=(),
            allowed_scopes=(),
            min_test_requirements=(),
            contract_defects=(
                "同级影响范围为空",
                "同级场景覆盖为空",
                "PR 未覆盖项与保留分支说明存在逃避或未闭环描述",
                "熔断停手汇报未提供最小复现反例代码",
            ),
        )
        diff = "diff --git a/app/core.py b/app/core.py\n+x = 1\n"
        evaluator = SurgicalBladesEvaluator(ReviewConfig(strictness="lenient"))
        blades = {b.blade: b for b in evaluator.evaluate(task_spec, diff, baseline, repo_facts=None)}

        blade1 = blades[BladeType.ROOT_CAUSE]
        assert blade1.passed is True
        assert "未启用仓内扫描" in blade1.observations[0]
        assert "静态规则检查通过" not in blade1.observations[0]

        blade2 = blades[BladeType.ABSTRACTION_GRANULARITY]
        assert blade2.passed is True and blade2.score == 0.9
        assert "同级影响范围为空" in blade2.observations
        assert "同级场景覆盖为空" in blade2.observations

        blade3 = blades[BladeType.EVOLUTION_THOROUGHNESS]
        assert blade3.passed is True and blade3.score == 0.9

        blade4 = blades[BladeType.COMPLEXITY_ROI]
        assert blade4.passed is True and blade4.score == 0.9


class TestContractValidator:
    """Validate Issue and PR contracts across standard, lightweight, closure, lexical, and draft rules."""

    def test_issue_contract_standard_lightweight_h1_stop_loss_and_placeholders(self) -> None:
        std_issue = (
            "## 摘要\n\n绝对路径匹配导致目录过滤误伤。\n\n"
            "- **问题类别**：`公共逻辑缺陷`\n- **关联事项**：无\n\n"
            "## 1. 现象与根因分析\n\n"
            "- **观测现象**：仓库放在 `/work/test/` 下漏检，当长度<阈值且耗时>上限时保持原样。\n"
            "- **根因定位**：`harness/rules/context_builder.py#L10` 传入 `<string>` 未归一化。\n\n"
            "## 2. 架构归属与影响范围\n\n"
            "- **目标公共层**：`harness/rules/context_builder.py`\n"
            "- **同级影响范围**：`square check`、`square review`\n- **待移除旧路径**：无\n\n"
            "## 3. 预期行为对照\n\n"
            "| 验证场景 | 当前表现 | 预期表现 |\n| :--- | :--- | :--- |\n"
            "| **触发场景**：嵌套 test 目录 | 漏扫 | 正常扫描 |\n\n"
            "## 4. 验收标准\n\n- [ ] 在公共构建器中改用相对路径过滤。\n"
            "<details><summary>现场日志</summary>\n\n```html\n<!-- fenced comment ok -->\n```\n</details>\n"
        )
        res_std = validate_issue_contract(std_issue, title="bug(rules): 目录忽略匹配误用绝对路径导致漏检")
        assert res_std.valid is True and res_std.mode == "standard" and res_std.issues == ()

        # Missing title (no --title and no H1) -> missing_title; H1 in body -> duplicate_h1
        assert "missing_title" in {i.code for i in validate_issue_contract(std_issue).issues}
        with_h1 = "# bug(rules): 正文重复一级标题\n\n" + std_issue
        assert "duplicate_h1" in {i.code for i in validate_issue_contract(with_h1, title="bug(rules): 正常标题").issues}

        light_issue = (
            "## 摘要\n\n更新规范文档并说明 `<!--` 注释禁令。\n\n"
            "- **关联事项**：无\n- **根因状态**：`明确范围（非业务代码）`\n\n"
            "## 1. 现象与目标\n\n"
            "- **复现条件 / 变更范围**：`specs/issue_contract.md`\n- **当前表现与目标**：补充轻量模板说明。\n\n"
            "## 2. 验收标准\n\n- [ ] 轻量模板章节结构完整。\n"
        )
        res_light = validate_issue_contract(light_issue, title="docs(specs): 补充轻量模板说明")
        assert res_light.valid is True and res_light.mode == "lightweight"

        # feat/refactor/perf Issue cannot use lightweight unless 根因状态 is 受阻熔断汇报 (+ <details> code fence)
        for biz_t in ("feat(cli): 新增功能", "refactor(ast): 重构解析", "perf(rules): 加速检查"):
            assert "mode_mismatch" in {i.code for i in validate_issue_contract(light_issue, title=biz_t).issues}
        stop_loss_no_block = light_issue.replace("`明确范围（非业务代码）`", "`受阻熔断汇报`")
        assert "missing_counterexample" in {
            i.code for i in validate_issue_contract(stop_loss_no_block, title="feat(cli): 受阻熔断汇报").issues
        }
        stop_loss_ok = stop_loss_no_block + "\n<details><summary>反例</summary>\n\n```python\nassert 1 == 2\n```\n</details>\n"
        assert validate_issue_contract(stop_loss_ok, title="feat(cli): 受阻熔断汇报").valid is True

        # Embedded single-backtick placeholder & file:// link caught
        bad_issue = (
            "# fix(rules): Issue 错用 fix 且残留注释\n\n<!-- 未剥离注释 -->\n## 摘要\n\n"
            "- **问题类别**：`架构契约缺陷` | `公共逻辑缺陷`\n"
            "## 1. 现象与根因分析\n\n"
            "- **观测现象**：在 `<触发输入或具体运行条件>` 下触发 file:///home/square/a.py\n"
        )
        codes = {i.code for i in validate_issue_contract(bad_issue).issues}
        assert {"duplicate_h1", "invalid_title", "html_comment", "placeholder", "file_uri", "missing_section"} <= codes

        with pytest.raises(ValueError):
            validate_issue_contract(light_issue, mode="invalid")

    def test_pr_contract_delivery_closure_paths_wip_and_draft_consistency(self) -> None:
        staged_title = "refactor(specs): 合并常驻工程与测试契约 (#12, 1/2)"
        staged_ok = (
            "## 摘要\n\n完成第一阶段契约收敛。\n\n"
            "- **关联事项**：关联 #12\n- **交付范围**：`分阶段交付 (1/2)`\n\n"
            "## 1. 架构变更与清理\n\n"
            "- **根因修改位置**：`harness/adjudication/contract_validator.py`\n"
            "- **同级场景覆盖**：Issue 与 PR 校验\n- **已移除旧路径**：无\n"
            "- **未覆盖项与保留分支**：暂未覆盖 E2E 同步，后续见 #43。\n\n"
            "## 2. 变更前后行为对照\n\n"
            "| 验证场景 | 变更前表现 | 变更后表现 |\n| :--- | :--- | :--- |\n"
            "| **触发场景**：分阶段 PR | 误拦 | 放行 |\n\n"
            "## 3. 测试与验证说明\n\n"
            "- **新增与更新测试**：`tests/unit/test_adjudication_regressions.py`\n"
            "- **变更测试断言说明**：无\n"
            "- **最小验证命令**：`pytest tests/unit/test_adjudication_regressions.py -q`\n"
        )
        res_ok = validate_pr_contract(staged_ok, title=staged_title)
        assert res_ok.valid is True and res_ok.mode == "standard"

        # Delivery closure checks: conflict, k<N with 无, multi-item missing #N, full with uncovered (CR-5)
        conflict_pr = staged_ok.replace("`分阶段交付 (1/2)`", "`完整交付`")
        assert "delivery_scope_conflict" in {i.code for i in validate_pr_contract(conflict_pr, title=staged_title).issues}
        staged_none_pr = staged_ok.replace("暂未覆盖 E2E 同步，后续见 #43。", "无")
        assert "staged_uncovered_required" in {i.code for i in validate_pr_contract(staged_none_pr, title=staged_title).issues}
        multi_unbound = staged_ok.replace("暂未覆盖 E2E 同步，后续见 #43。", "\n  - 暂未覆盖 TOML（#43）\n  - 暂未覆盖 E2E 同步")
        assert "staged_tracking_missing" in {i.code for i in validate_pr_contract(multi_unbound, title=staged_title).issues}
        multi_bound = multi_unbound.replace("- 暂未覆盖 E2E 同步", "- 暂未覆盖 E2E 同步（#44）")
        assert validate_pr_contract(multi_bound, title=staged_title).valid is True
        full_title = "refactor(specs): 完整收敛工程与测试契约"
        assert "uncovered_in_full_delivery" in {i.code for i in validate_pr_contract(conflict_pr, title=full_title).issues}
        ext_dep_pr = conflict_pr.replace("暂未覆盖 E2E 同步，后续见 #43。", "保留旧 CLI 参数（外部公共契约弃用期至 v2.0 下线，跟踪 #88）")
        assert validate_pr_contract(ext_dep_pr, title=full_title).valid is True

        # WIP requires explicit is_draft=True (no hidden 'PR 状态' key); normal prose '未完成草稿' is NOT WIP
        wip_title = "feat(cli): [WIP] 新增命令初稿"
        assert "draft_mismatch" in {i.code for i in validate_pr_contract(staged_ok, title=wip_title, is_draft=False).issues}
        assert validate_pr_contract(staged_ok, title=wip_title, is_draft=True).valid is True
        normal_title = "fix(adjudication): 拦截未完成草稿逃逸合并检查"
        assert validate_pr_contract(staged_ok.replace("`分阶段交付 (1/2)`", "`完整交付`").replace("暂未覆盖 E2E 同步，后续见 #43。", "无"), title=normal_title).valid is True

        # Core standard fields cannot be '无', and ## 2 table cannot be empty
        none_core = staged_ok.replace("`harness/adjudication/contract_validator.py`", "无")
        assert "invalid_none_declaration" in {i.code for i in validate_pr_contract(none_core, title=staged_title).issues}
        empty_tbl = staged_ok.replace("| **触发场景**：分阶段 PR | 误拦 | 放行 |", "| <触发场景> | <前> | <后> |")
        assert "empty_comparison_table" in {i.code for i in validate_pr_contract(empty_tbl, title=staged_title).issues}

        # Objective changed_files / diff_text blocks lightweight escape even with chore/docs/test title
        assert is_lightweight_eligible_paths(["README.md", "tests/unit/test_cli.py", ".gitignore"]) is True
        for bad_path in ("harness/rules/engine.py", ".harness.json", "pyproject.toml", ".agents/hooks.json", "requirements.txt"):
            assert is_lightweight_eligible_paths([bad_path]) is False
        light_pr = (
            "## 摘要\n\n补充 CLI 契约命令说明。\n\n- **关联事项**：无\n\n"
            "## 1. 变更清单\n\n- `README.md`：新增命令说明\n- **已移除旧资产**：无\n\n"
            "## 2. 验证方式\n\n```bash\nsquare check .\n```\n"
        )
        assert validate_pr_contract(light_pr, title="docs(cli): 补充契约命令说明", changed_files=["README.md"]).valid is True
        res_cfg_escape = validate_pr_contract(light_pr, title="chore(config): 调整门禁阈值", changed_files=[".harness.json"])
        assert res_cfg_escape.valid is False and "mode_mismatch" in {i.code for i in res_cfg_escape.issues}
        res_diff_escape = validate_pr_contract(light_pr, title="docs(cli): 附带改代码", diff_text="diff --git a/harness/cli/entrypoint.py b/harness/cli/entrypoint.py\n+x=1\n")
        assert res_diff_escape.valid is False and "mode_mismatch" in {i.code for i in res_diff_escape.issues}

        with pytest.raises(ValueError):
            validate_pr_contract(light_pr, title="docs(cli): 非法模式", mode="bogus")

    def test_placeholder_lexical_boundaries_fenced_fields_and_cross_paragraph_comments(self) -> None:
        # Comparison operators & Chinese math comparisons are NOT placeholders; single-backtick & escaped ARE
        assert is_template_placeholder("原断言按总长 <= 35 字 -> 现改为正文 <= 35 字。") is False
        assert is_template_placeholder("当长度<阈值且耗时>上限时保持原样") is False
        assert is_template_placeholder("长度<35且分数>0，支持 dict[str, Any] => bool") is False
        assert is_template_placeholder("<1～2 句平实说明底层公共机制>") is True
        assert is_template_placeholder("在 `<触发输入或具体运行条件>` 下触发异常") is True
        assert is_template_placeholder(r"escaped \`<占位符>\` caught") is True

        # CR-2/CR-3: Escaped backtick placeholder in table cell is filtered out; fenced fields ignored
        tricky_table = (
            "## 2. 变更前后行为对照\n\n"
            "| 验证场景 | 变更前表现 | 变更后表现 |\n| :--- | :--- | :--- |\n"
            r"| \`<占位符>\` | 假行 | 假行 |" + "\n"
            "| `unclosed | 实测前 | 实测后 |\n"
        )
        rows = extract_comparison_rows(tricky_table)
        assert len(rows) == 1 and rows[0][0] == "`unclosed"

        fenced_and_comment_fields = (
            "```markdown\n- **交付范围**：`分阶段交付 (1/2)`\n```\n"
            "<!--\n- **根因修改位置**：fake\n-->\n"
            "- **交付范围**：`完整交付`\n"
        )
        assert extract_contract_field(fenced_and_comment_fields, "交付范围") == (True, "`完整交付`")
        assert extract_contract_field(fenced_and_comment_fields, "根因修改位置") == (False, "")

        # Cross-paragraph inline-code `<!--` ... `-->` must NOT swallow middle sections (CR-4)
        pr_body = (
            "## 摘要\n\n本次禁止 `<!--` 注释，确保 WIP 草稿未标 Draft 时被拦截。\n\n"
            "- **关联事项**：无\n- **交付范围**：`完整交付`\n\n"
            "## 1. 架构变更与清理\n\n"
            "- **根因修改位置**：`harness/adjudication/contract_validator.py` —— 支持 `<type>(<scope>): <简体中文描述>` 标题校验。\n"
            "- **同级场景覆盖**：确保 ``<!--`` 与 `` `<!--` `` 行内代码不误报，当长度<阈值且耗时>上限时放行。\n"
            "- **已移除旧路径**：无\n- **未覆盖项与保留分支**：无\n\n"
            "## 2. 变更前后行为对照\n\n"
            "| 验证场景 | 变更前表现 | 变更后表现 |\n| :--- | :--- | :--- |\n"
            "| **触发场景**：执行 `square contract-check --type pr <PR文档路径或->` | 误报占位符 | 正常放行 |\n\n"
            "## 3. 测试与验证说明\n\n"
            "- **新增与更新测试**：`tests/unit/test_adjudication_regressions.py` 校验 `-->` 闭合。\n"
            "- **变更测试断言说明**：原断言按总长 <= 35 字 -> 现改为正文 <= 35 字。\n"
            "- **最小验证命令**：`pytest tests/unit/test_adjudication_regressions.py -q`\n"
        )
        res = validate_pr_contract(pr_body, title="feat(adjudication): 完善契约校验并放行行内语法说明")
        assert res.valid is True and res.issues == ()

        # Unselected enum template & whitespace-padded titles rejected
        assert "placeholder" in {
            i.code for i in validate_pr_contract(pr_body.replace("`完整交付`", "`完整交付` | `分阶段交付 (k/N)`"), title="feat(adjudication): 校验占位符").issues
        }
        assert validate_pr_title("fix(rules): 修复问题 (#0, 3/2) ") is False
        assert validate_pr_title(" fix(rules): 修复问题") is False
        assert validate_issue_title("bug(rules): 修复问题 ") is False

        # Hollow standard docs & business PR types cannot escape into lightweight mode
        hollow_pr = "## 摘要\n\n说明。\n\n## 1. 架构变更与清理\n\n内容。\n\n## 2. 变更前后行为对照\n\n内容。\n\n## 3. 测试与验证说明\n\n内容。\n"
        assert "missing_field" in {i.code for i in validate_pr_contract(hollow_pr, title="feat(rules): 补齐规则校验").issues}
        hollow_issue = "## 摘要\n\n说明。\n\n## 1. 现象与根因分析\n\n现象。\n\n## 2. 架构归属与影响范围\n\n范围。\n\n## 3. 预期行为对照\n\n对照。\n\n## 4. 验收标准\n\n- [ ] 验收。\n"
        assert "missing_field" in {i.code for i in validate_issue_contract(hollow_issue, title="bug(rules): 缺陷说明").issues}
        light_biz = "## 摘要\n\n改核心规则。\n- **关联事项**：无\n\n## 1. 变更清单\n\n- `harness/rules/engine.py`：改动\n- **已移除旧资产**：无\n\n## 2. 验证方式\n\n```bash\nsquare check .\n```\n"
        for biz_type in ("feat", "fix", "refactor", "perf"):
            biz_title = f"{biz_type}(rules): 新增核心静态检查规则"
            assert validate_pr_contract(light_biz, title=biz_title, mode="auto").valid is False
            assert "mode_mismatch" in {i.code for i in validate_pr_contract(light_biz, title=biz_title, mode="lightweight").issues}
        light_bug = "## 摘要\n\n待排查异常。\n- **关联事项**：无\n- **根因状态**：`待排查`\n\n## 1. 现象与目标\n\n- **复现条件 / 变更范围**：`square check .`\n- **当前表现与目标**：定位根因。\n\n## 2. 验收标准\n\n- [ ] 复现并定位。\n"
        assert validate_issue_contract(light_bug, title="bug(rules): 扫描异常待排查").valid is True

        # Backticked real local file:// URIs must be rejected across Issue / PR / Review, while bare `file://` passes
        for bad_uri in (
            "`file:///home/square/harness/config/loader.py#L10`",
            "`FILE:///Users/dev/app.py`",
            "``file:///home/square/a.py``",
            "`file://C:/Users/dev/app.py`",
        ):
            pr_uri = validate_pr_contract(
                pr_body.replace("`harness/adjudication/contract_validator.py`", bad_uri),
                title="feat(adjudication): 校验反引号内本地链接",
            )
            assert pr_uri.valid is False and "file_uri" in {i.code for i in pr_uri.issues}
            issue_uri = validate_issue_contract(
                light_bug.replace("`square check .`", bad_uri),
                title="bug(rules): 校验反引号内本地链接",
            )
            assert issue_uri.valid is False and "file_uri" in {i.code for i in issue_uri.issues}
        pr_bare_mention = validate_pr_contract(
            pr_body.replace("禁止 `<!--` 注释", "禁止 `file://` 与 `file:///` 及 `file:///...` 协议"),
            title="feat(adjudication): 放行纯协议名说明",
        )
        assert pr_bare_mention.valid is True

        # Staged delivery without explicit (k/N) + 未覆盖项=无 must fail; final stage (2/2) + 无 passes
        staged_no_ratio = validate_pr_contract(
            pr_body.replace("- **交付范围**：`完整交付`", "- **交付范围**：`分阶段交付`"),
            title="feat(adjudication): 分阶段交付缺比例校验",
        )
        assert staged_no_ratio.valid is False
        assert "staged_uncovered_required" in {i.code for i in staged_no_ratio.issues}
        staged_final = validate_pr_contract(
            pr_body.replace("- **交付范围**：`完整交付`", "- **交付范围**：`分阶段交付 (2/2)`"),
            title="feat(adjudication): 分阶段终阶段收尾 (#12, 2/2)",
        )
        assert staged_final.valid is True

    def test_formatter_json_sanitization_dedup_and_linear_comment_p2(self) -> None:
        formatter = InvertedPyramidFormatter()
        blades = [
            BladeResult(
                blade=BladeType.ROOT_CAUSE,
                passed=True,
                score=1.0,
                observations=("见 [foo.py](file:///home/square/foo.py)",),
                severity="NONE",
            )
        ]
        dup_p2 = (
            "建议优化 [foo.py](file:///home/square/foo.py)",
            "建议优化 `foo.py`",
        )
        raw_cause = "参见 file:///home/square/foo.py 早期方向提示"

        md_inv = formatter.format(
            "task", "diff --git a/foo.py b/foo.py\n+x=1\n", None, blades,
            Verdict.COMMENT, raw_cause, enforce_inverted_pyramid=True, p2_suggestions=dup_p2,
        )
        md_lin = formatter.format(
            "task", "diff --git a/foo.py b/foo.py\n+x=1\n", None, blades,
            Verdict.COMMENT, raw_cause, enforce_inverted_pyramid=False, p2_suggestions=dup_p2,
        )
        js_raw = formatter.format_json(
            task_spec="task", pr_diff="diff --git a/foo.py b/foo.py\n+x=1\n", baseline=None,
            blade_evaluations=blades, verdict=Verdict.COMMENT, fatal_cause=raw_cause,
            p2_suggestions=dup_p2,
        )
        payload = json.loads(js_raw)

        assert "file:///" not in md_inv and "file:///" not in md_lin and "file:///" not in js_raw
        assert payload["p2_suggestions"] == ["建议优化 `foo.py`"]
        assert "建议优化 `foo.py`" in md_inv and "建议优化 `foo.py`" in md_lin
        assert md_lin.count("建议优化 `foo.py`") == 1

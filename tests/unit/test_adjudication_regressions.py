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
        assert AdjudicationEngine().adjudicate(none_spec, diff).verdict == Verdict.REJECT_REFACTOR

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
        assert engine.adjudicate(batch_no_kw, batch_diff).verdict == Verdict.REJECT_REFACTOR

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
        assert blocked.verdict == Verdict.REJECT_REFACTOR
        assert "pkg/consumer.py:3" in blocked.fatal_cause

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
        assert report.verdict == Verdict.REJECT_REFACTOR
        assert "pkg/caller.py:3" in report.fatal_cause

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
    """Validate Issue and PR contracts across standard, lightweight, comment, placeholder, and draft rules."""

    def test_issue_contract_standard_lightweight_comments_and_placeholders(self) -> None:
        std_issue = (
            "# bug(rules): 目录忽略匹配误用绝对路径导致漏检\n\n"
            "## 摘要\n\n绝对路径匹配导致目录过滤误伤。\n\n"
            "- **问题类别**：`公共逻辑缺陷`\n"
            "- **关联事项**：无\n\n"
            "## 1. 现象与根因分析\n\n"
            "- **观测现象**：仓库放在 `/work/test/` 下漏检，当 a < b 且 c > d 时保持原样。\n"
            "- **根因定位**：`harness/rules/context_builder.py#L10` 传入 `<string>` 未归一化。\n\n"
            "## 2. 架构归属与影响范围\n\n"
            "- **目标公共层**：`harness/rules/context_builder.py`\n"
            "- **同级影响范围**：`square check`、`square review`\n"
            "- **待移除旧路径**：无\n\n"
            "## 3. 预期行为对照\n\n"
            "| 验证场景 | 当前表现 | 预期表现 |\n"
            "| :--- | :--- | :--- |\n"
            "| **触发场景**：嵌套 test 目录 | 漏扫 | 正常扫描 |\n\n"
            "## 4. 验收标准\n\n"
            "- [ ] 在公共构建器中改用相对路径过滤。\n"
            "<details><summary>现场日志</summary>\n\n```html\n<!-- fenced comment ok -->\n```\n</details>\n"
        )
        res_std = validate_issue_contract(std_issue)
        assert res_std.valid is True
        assert res_std.mode == "standard"
        assert res_std.issues == ()

        light_issue = (
            "## 摘要\n\n更新规范文档并说明 `<!--` 注释禁令。\n\n"
            "- **关联事项**：无\n"
            "- **根因状态**：`明确范围（非业务代码）`\n\n"
            "## 1. 现象与目标\n\n"
            "- **复现条件 / 变更范围**：`specs/issue_contract.md`\n"
            "- **当前表现与目标**：补充轻量模板说明。\n\n"
            "## 2. 验收标准\n\n"
            "- [ ] 轻量模板章节结构完整。\n"
        )
        res_light = validate_issue_contract(light_issue, title="docs(specs): 补充轻量模板说明")
        assert res_light.valid is True
        assert res_light.mode == "lightweight"

        bad_issue = (
            "# fix(rules): Issue 错用 fix 且残留注释\n\n"
            "<!-- 未剥离注释 -->\n"
            "## 摘要\n\n"
            "- **问题类别**：`架构契约缺陷` | `公共逻辑缺陷`\n"
            "## 1. 现象与根因分析\n\n"
            "- **根因定位**：<所属架构层级与核心公共模块路径>\n"
        )
        res_bad = validate_issue_contract(bad_issue)
        assert res_bad.valid is False
        codes = {i.code for i in res_bad.issues}
        assert {"invalid_title", "html_comment", "placeholder", "missing_section"} <= codes

        with pytest.raises(ValueError):
            validate_issue_contract(light_issue, mode="invalid")

    def test_pr_contract_standard_lightweight_staged_and_draft_consistency(self) -> None:
        staged_ok = (
            "# refactor(specs): 合并常驻工程与测试契约 (#12, 1/2)\n\n"
            "## 摘要\n\n完成第一阶段契约收敛。\n\n"
            "- **关联事项**：关联 #12\n"
            "- **交付范围**：`分阶段交付 (1/2)`\n"
            "- **PR 状态**：`Ready`\n\n"
            "## 1. 架构变更与清理\n\n"
            "- **根因修改位置**：`harness/adjudication/contract_validator.py`\n"
            "- **同级场景覆盖**：Issue 与 PR 校验\n"
            "- **已移除旧路径**：无\n"
            "- **未覆盖项与保留分支**：暂未覆盖 E2E 同步，后续见 #43。\n\n"
            "## 2. 变更前后行为对照\n\n"
            "| 验证场景 | 变更前表现 | 变更后表现 |\n"
            "| :--- | :--- | :--- |\n"
            "| **触发场景**：分阶段 PR | 误拦 | 放行 |\n\n"
            "## 3. 测试与验证说明\n\n"
            "- **新增与更新测试**：`tests/unit/test_adjudication_regressions.py`\n"
            "- **变更测试断言说明**：无\n"
            "- **最小验证命令**：`pytest tests/unit/test_adjudication_regressions.py -q`\n"
        )
        res_ok = validate_pr_contract(staged_ok)
        assert res_ok.valid is True
        assert res_ok.mode == "standard"

        staged_no_issue = staged_ok.replace("后续见 #43", "后续再补")
        res_no_issue = validate_pr_contract(staged_no_issue)
        assert res_no_issue.valid is False
        assert "staged_tracking_missing" in {i.code for i in res_no_issue.issues}

        wip_ready = staged_ok.replace("`分阶段交付 (1/2)`", "WIP 草稿")
        res_wip_ready = validate_pr_contract(wip_ready)
        assert res_wip_ready.valid is False
        assert "draft_mismatch" in {i.code for i in res_wip_ready.issues}

        wip_draft = wip_ready.replace("`Ready`", "`Draft`")
        assert validate_pr_contract(wip_draft).valid is True

        light_pr = (
            "## 摘要\n\n补充 CLI 契约命令说明。\n\n"
            "- **关联事项**：无\n\n"
            "## 1. 变更清单\n\n"
            "- `README.md`：新增命令说明\n"
            "- **已移除旧资产**：无\n\n"
            "## 2. 验证方式\n\n"
            "```bash\nsquare check .\n```\n"
        )
        res_light_pr = validate_pr_contract(light_pr, title="docs(cli): 补充契约命令说明")
        assert res_light_pr.valid is True
        assert res_light_pr.mode == "lightweight"

        with pytest.raises(ValueError):
            validate_pr_contract(light_pr, mode="bogus")

    def test_placeholder_inline_code_multi_backtick_and_operators_no_false_positives(self) -> None:
        # 1a: <=, ->, =>, <35...>0 comparison/arrow tokens are NOT placeholders
        assert is_template_placeholder("原断言按总长 <= 35 字 -> 现改为正文 <= 35 字。") is False
        assert is_template_placeholder("长度<35且分数>0，支持 dict[str, Any] => bool") is False
        assert is_template_placeholder("<1～2 句平实说明底层公共机制>") is True
        assert is_template_placeholder("`<所属架构层级与核心公共模块路径>`", allow_standalone_backtick=True) is True

        # 1c: CommonMark multi-backtick inline code stripping
        assert "<!--" not in strip_inline_code_spans("确保 ``<!--`` 与 `` `<!--` `` 行内代码注释不误报")
        assert "<!--" in strip_inline_code_spans("未闭合 `<!-- 真实注释")

        # 1a + 1b + 1c + 3b combined in a valid standard Ready PR mentioning WIP & inline syntax
        pr_body = (
            "# feat(adjudication): 完善契约校验并放行行内语法说明\n\n"
            "## 摘要\n\n"
            "本次完善 PR 契约校验，确保 WIP 草稿未标 Draft 时被拦截，避免未完成草稿误合并。\n\n"
            "- **关联事项**：无\n"
            "- **交付范围**：`完整交付`\n"
            "- **PR 状态**：`Ready`\n\n"
            "## 1. 架构变更与清理\n\n"
            "- **根因修改位置**：`harness/adjudication/contract_validator.py` —— 支持 `<type>(<scope>): <简体中文描述>` 标题校验。\n"
            "- **同级场景覆盖**：确保 ``<!--`` 与 `` `<!--` `` 行内代码注释不误报，长度<35且分数>0 正常放行。\n"
            "- **已移除旧路径**：无\n"
            "- **未覆盖项与保留分支**：无\n\n"
            "## 2. 变更前后行为对照\n\n"
            "| 验证场景 | 变更前表现 | 变更后表现 |\n"
            "| :--- | :--- | :--- |\n"
            "| **触发场景**：执行 `square contract-check --type pr <PR文档路径或->` | 误报占位符 | 正常放行 |\n\n"
            "## 3. 测试与验证说明\n\n"
            "- **新增与更新测试**：`tests/unit/test_adjudication_regressions.py`\n"
            "- **变更测试断言说明**：原断言按总长 <= 35 字 -> 现改为正文 <= 35 字。\n"
            "- **最小验证命令**：`pytest tests/unit/test_adjudication_regressions.py -q`\n"
        )
        res = validate_pr_contract(pr_body)
        assert res.valid is True and res.issues == ()

    def test_missing_fields_optional_enum_template_business_pr_escape_and_title_whitespace(self) -> None:
        # 2a: Hollow standard PR/Issue with headings only -> missing_field
        hollow_pr = (
            "# feat(rules): 补齐规则校验\n\n"
            "## 摘要\n\n说明。\n\n"
            "## 1. 架构变更与清理\n\n内容。\n\n"
            "## 2. 变更前后行为对照\n\n内容。\n\n"
            "## 3. 测试与验证说明\n\n内容。\n"
        )
        res_hollow_pr = validate_pr_contract(hollow_pr)
        assert res_hollow_pr.valid is False
        assert "missing_field" in {i.code for i in res_hollow_pr.issues}

        hollow_issue = (
            "# bug(rules): 缺陷说明\n\n"
            "## 摘要\n\n说明。\n\n## 1. 现象与根因分析\n\n现象。\n\n"
            "## 2. 架构归属与影响范围\n\n范围。\n\n## 3. 预期行为对照\n\n对照。\n\n## 4. 验收标准\n\n- [ ] 验收。\n"
        )
        res_hollow_issue = validate_issue_contract(hollow_issue)
        assert res_hollow_issue.valid is False
        assert "missing_field" in {i.code for i in res_hollow_issue.issues}

        # 2b: Optional 'PR 状态' retaining unselected '`Ready` | `Draft`' template -> placeholder
        pr_unselected_status = (
            "# docs(specs): 补充状态说明\n\n"
            "## 摘要\n\n更新文档。\n- **关联事项**：无\n- **PR 状态**：`Ready` | `Draft`\n\n"
            "## 1. 变更清单\n\n- `specs/pr_contract.md`：更新\n- **已移除旧资产**：无\n\n"
            "## 2. 验证方式\n\n```bash\nsquare check .\n```\n"
        )
        res_opt = validate_pr_contract(pr_unselected_status)
        assert res_opt.valid is False
        assert "placeholder" in {i.code for i in res_opt.issues}

        # 2c: Business-code PR types (feat/fix/refactor/perf) cannot escape into lightweight mode
        light_body = (
            "## 摘要\n\n改核心规则。\n- **关联事项**：无\n\n"
            "## 1. 变更清单\n\n- `harness/rules/engine.py`：改动\n- **已移除旧资产**：无\n\n"
            "## 2. 验证方式\n\n```bash\nsquare check .\n```\n"
        )
        for biz_type in ("feat", "fix", "refactor", "perf"):
            biz_title = f"{biz_type}(rules): 新增核心静态检查规则"
            assert validate_pr_contract(light_body, title=biz_title, mode="auto").valid is False
            res_forced = validate_pr_contract(light_body, title=biz_title, mode="lightweight")
            assert res_forced.valid is False
            assert "mode_mismatch" in {i.code for i in res_forced.issues}
        # Issue lightweight still allows uninvestigated bug
        light_bug_issue = (
            "## 摘要\n\n待排查异常。\n- **关联事项**：无\n- **根因状态**：`待排查`\n\n"
            "## 1. 现象与目标\n\n- **复现条件 / 变更范围**：`square check .`\n- **当前表现与目标**：定位根因。\n\n"
            "## 2. 验收标准\n\n- [ ] 复现并定位。\n"
        )
        assert validate_issue_contract(light_bug_issue, title="bug(rules): 扫描异常待排查").valid is True

        # 3a: Leading/trailing whitespace rejected so staged suffix validation cannot be bypassed
        assert validate_pr_title("fix(rules): 修复问题 (#0, 3/2) ") is False
        assert validate_pr_title(" fix(rules): 修复问题") is False
        assert validate_issue_title("bug(rules): 修复问题 ") is False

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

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
    strip_contract_field,
    validate_pr_title,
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
        report = InvertedPyramidFormatter().format(
            "task", multi_diff, None, blades, Verdict.REJECT_REFACTOR, "源头未闭环"
        )
        assert "- **代码位置**：`src/配置.py`" in report
        assert "`需要修改src/配置.py`" not in report
        assert "- **代码位置**：`d_ui/view.py`" in report

    def test_pr_title_over_35_chars_and_contract_table_escapes(self) -> None:
        assert validate_pr_title("refactor(ast): `AST` 解析缓存统一归一") is True
        assert validate_pr_title("fix(rules): `TestContractRule` 放行星号解包断言") is False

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

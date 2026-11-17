"""Adversarial stress-test suite for Layer L4 Unanchored Adjudication.

Targeting:
- Empty diffs, zero-line patches, whitespace-only diffs (AdjudicationError / exit code 2)
- Massive diffs (5,000+ lines, 10,000+ lines) SLA benchmark (< 5.0s)
- Binary diffs and pure file renames
- Pure deletions of legacy code (Blade 3)
- Deeply nested if statements, literal dispatch dicts, sample-named classes (Blade 2)
- Tautological tests (assert True) and poison tests (Blade 5)
- Stop-loss reports without counterexamples (Blade 4)
- Top 3 lines inverted pyramid format assertions
- Extreme edge cases (long lines, null bytes, special characters)
"""

from __future__ import annotations

import time

import pytest

from harness.adjudication.baseline_modeler import (
    AdjudicationEngine,
    BaselineModeler,
    CounterfactualBaseline,
)
from harness.adjudication.formatter import InvertedPyramidFormatter
from harness.adjudication.surgical_blades import (
    BladeResult,
    BladeType,
    SurgicalBladesEvaluator,
)
from harness.cli.entrypoint import main
from harness.foundation.exceptions import AdjudicationError
from harness.foundation.types import Verdict


@pytest.fixture
def empty_baseline() -> CounterfactualBaseline:
    return CounterfactualBaseline(
        task_goal="统一测试目标",
        problem_type="general",
        expected_layer="foundation",
        ideal_approach="极简正道",
        forbidden_shortcuts=(),
        sibling_scenarios=(),
        expected_removals=(),
        allowed_scopes=(),
        min_test_requirements=(),
    )


class TestEmptyAndWhitespaceDiffs:
    """Adversarial testing on empty diff strings, zero-line patches, and whitespace diffs."""

    @pytest.mark.parametrize(
        "empty_diff",
        [
            "",
            "   ",
            "\t",
            "\n",
            "\r\n",
            "   \n\t  \r\n  ",
        ],
    )
    def test_adjudicate_rejects_empty_and_whitespace_diff(
        self, empty_diff: str
    ) -> None:
        engine = AdjudicationEngine()
        with pytest.raises(AdjudicationError) as exc_info:
            engine.adjudicate(task_spec="正常任务定义", pr_diff=empty_diff)
        assert "Diff content cannot be empty" in str(exc_info.value)

    @pytest.mark.parametrize(
        "empty_task",
        [
            "",
            "   ",
            "\t",
            "\n",
            "   \n\t  \r\n  ",
        ],
    )
    def test_adjudicate_rejects_empty_task_spec(self, empty_task: str) -> None:
        engine = AdjudicationEngine()
        diff = "diff --git a/a.py b/a.py\n+x = 1\n"
        with pytest.raises(AdjudicationError) as exc_info:
            engine.adjudicate(task_spec=empty_task, pr_diff=diff)
        assert "Task specification must be a non-empty string" in str(exc_info.value)

    def test_cli_review_empty_diff_returns_exit_code_2(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        code = main(["review", "--task", "任务目标", "--diff", "   \n\t  "])
        assert code == 2
        captured = capsys.readouterr()
        assert "Error: Diff content cannot be empty" in captured.err


class TestMassiveDiffPerformance:
    """Stress testing massive 5,000+ line diffs against < 5.0s SLA."""

    def test_5000_line_diff_completes_within_sla(self) -> None:
        diff_lines = [
            "diff --git a/core/huge_module.py b/core/huge_module.py",
            "--- a/core/huge_module.py",
            "+++ b/core/huge_module.py",
            "@@ -0,0 +1,5000 @@",
        ]
        diff_lines.extend(
            f"+def handler_{i}(x: int) -> int: return x + {i}" for i in range(5000)
        )
        massive_diff = "\n".join(diff_lines) + "\n"

        engine = AdjudicationEngine()
        start = time.perf_counter()
        report = engine.adjudicate(
            task_spec="批量重组大型核心服务模块",
            pr_diff=massive_diff,
        )
        elapsed = time.perf_counter() - start

        assert elapsed < 5.0, f"5000-line diff took {elapsed:.3f}s (exceeded 5.0s SLA)"
        assert report.verdict in (Verdict.MERGE, Verdict.HOLD, Verdict.REJECT_REFACTOR)
        assert len(report.markdown_output) > 100

    def test_10000_line_adversarial_diff_with_near_miss_patterns(self) -> None:
        diff_lines = [
            "diff --git a/core/mega.py b/core/mega.py",
            "--- a/core/mega.py",
            "+++ b/core/mega.py",
            "@@ -0,0 +1,10000 @@",
        ]
        for i in range(10000):
            if i % 100 == 0:
                diff_lines.append(
                    f"+    # Near miss regex: if status is None but not fallback {i}"
                )
            elif i % 250 == 0:
                diff_lines.append(f"+    assert custom_checker({i}) == {i * 2}")
            else:
                diff_lines.append(f"+    record_{i} = process_entry({i})")
        massive_diff = "\n".join(diff_lines) + "\n"

        engine = AdjudicationEngine()
        start = time.perf_counter()
        report = engine.adjudicate(
            task_spec="十万级超大变更吞吐压力测试",
            pr_diff=massive_diff,
        )
        elapsed = time.perf_counter() - start

        assert elapsed < 5.0, f"10000-line diff took {elapsed:.3f}s (exceeded 5.0s SLA)"
        assert report.verdict == Verdict.MERGE


class TestBinaryDiffsAndRenames:
    """Testing diffs with binary files, renames, and mixed content."""

    def test_pure_binary_diff(self) -> None:
        binary_diff = (
            "diff --git a/assets/image.png b/assets/image.png\n"
            "new file mode 100644\n"
            "index 0000000..abcdef1\n"
            "Binary files /dev/null and b/assets/image.png differ\n"
        )
        engine = AdjudicationEngine()
        report = engine.adjudicate("新增静态图标资源", binary_diff)
        assert report.verdict == Verdict.MERGE
        assert all(b.passed for b in report.blade_evaluations)

    def test_mixed_binary_and_code_diff(self) -> None:
        mixed_diff = (
            "diff --git a/assets/icon.png b/assets/icon.png\n"
            "index 1111111..2222222 100644\n"
            "Binary files a/assets/icon.png and b/assets/icon.png differ\n"
            "diff --git a/harness/config/loader.py b/harness/config/loader.py\n"
            "--- a/harness/config/loader.py\n"
            "+++ b/harness/config/loader.py\n"
            "@@ -1,2 +1,3 @@\n"
            "+def get_icon_path(): return 'assets/icon.png'\n"
        )
        engine = AdjudicationEngine()
        report = engine.adjudicate("更新资源图标并支持路径读取", mixed_diff)
        assert report.verdict == Verdict.MERGE

    def test_pure_rename_diff(self) -> None:
        rename_diff = (
            "diff --git a/service/old_calculator.py b/service/calculator.py\n"
            "similarity index 100%\n"
            "rename from service/old_calculator.py\n"
            "rename to service/calculator.py\n"
        )
        engine = AdjudicationEngine()
        report = engine.adjudicate("规范计算服务命名", rename_diff)
        assert report.verdict == Verdict.MERGE
        assert all(b.passed for b in report.blade_evaluations)


class TestPureDeletionsLegacyCode:
    """Blade 3: Pure deletions of legacy code must pass evolution thoroughness."""

    def test_pure_file_deletion(self, empty_baseline: CounterfactualBaseline) -> None:
        deletion_diff = (
            "diff --git a/legacy/deprecated_helper.py b/legacy/deprecated_helper.py\n"
            "deleted file mode 100644\n"
            "--- a/legacy/deprecated_helper.py\n"
            "+++ /dev/null\n"
            "@@ -1,25 +0,0 @@\n"
            "-def old_func():\n"
            "-    return 1\n"
        )
        evaluator = SurgicalBladesEvaluator()
        result = evaluator._eval_evolution_thoroughness(
            "彻底清退废弃模块", deletion_diff, empty_baseline
        )
        assert result.passed is True
        assert result.score == 1.0
        assert "纯删除废弃旧代码" in result.observations[0]

    def test_pure_deletion_with_comments_only(
        self, empty_baseline: CounterfactualBaseline
    ) -> None:
        deletion_diff = (
            "diff --git a/core/service.py b/core/service.py\n"
            "--- a/core/service.py\n"
            "+++ b/core/service.py\n"
            "@@ -10,10 +10,2 @@\n"
            "+# Deprecated legacy path removed per RFC 12\n"
            "-def legacy_v1():\n"
            "-    pass\n"
        )
        evaluator = SurgicalBladesEvaluator()
        result = evaluator._eval_evolution_thoroughness(
            "移除废弃接口", deletion_diff, empty_baseline
        )
        assert result.passed is True
        assert result.score == 1.0


class TestBlade2NestedIfsAndDispatchDicts:
    """Blade 2: Deeply nested if statements, sample dicts, and sample classes must fail."""

    def test_nested_if_sample_branch_fails_blade2(
        self, empty_baseline: CounterfactualBaseline
    ) -> None:
        diff = (
            "diff --git a/core/router.py b/core/router.py\n"
            "--- a/core/router.py\n"
            "+++ b/core/router.py\n"
            "@@ -10,2 +10,7 @@\n"
            "+def route(action, context):\n"
            "+    if action == 'view':\n"
            "+        if sample_id == 'sample_01':\n"
            "+            return 42\n"
        )
        evaluator = SurgicalBladesEvaluator()
        res = evaluator._eval_abstraction_granularity(
            "处理路由分发", diff, empty_baseline
        )
        assert res.passed is False
        assert "P0 阻断" in res.fatal_cause

    def test_literal_sample_dict_fails_blade2(
        self, empty_baseline: CounterfactualBaseline
    ) -> None:
        diff = (
            "diff --git a/core/router.py b/core/router.py\n"
            "--- a/core/router.py\n"
            "+++ b/core/router.py\n"
            "@@ -1,2 +1,5 @@\n"
            "+SAMPLE_OVERRIDES = {\n"
            "+    'sample_01': 'fast_result',\n"
            "+}\n"
        )
        evaluator = SurgicalBladesEvaluator()
        res = evaluator._eval_abstraction_granularity(
            "路由分发表", diff, empty_baseline
        )
        assert res.passed is False
        assert "P0 阻断" in res.fatal_cause

    def test_prefixed_sample_class_fails_blade2(
        self, empty_baseline: CounterfactualBaseline
    ) -> None:
        """Classes with prefix before San/Sample (e.g. ZhangSan, UserSample) fail."""
        for class_name in ("ZhangSanProcessor", "UserSanService", "ASampleProcessor"):
            diff = (
                "diff --git a/core/handler.py b/core/handler.py\n"
                "--- a/core/handler.py\n"
                "+++ b/core/handler.py\n"
                "@@ -1,2 +1,4 @@\n"
                f"+class {class_name}:\n"
                "+    def handle(self): return 1\n"
            )
            evaluator = SurgicalBladesEvaluator()
            res = evaluator._eval_abstraction_granularity(
                "增加个体处理器", diff, empty_baseline
            )
            assert res.passed is False
            assert "P0 阻断" in res.fatal_cause

    def test_sample_named_class_starting_with_sample_fails_blade2(
        self, empty_baseline: CounterfactualBaseline
    ) -> None:
        """Adversarial challenge: classes starting directly with 'Sample' MUST fail Blade 2."""
        diff = (
            "diff --git a/core/handler.py b/core/handler.py\n"
            "--- a/core/handler.py\n"
            "+++ b/core/handler.py\n"
            "@@ -1,2 +1,4 @@\n"
            "+class SampleRequestHandler:\n"
            "+    def handle(self): return 1\n"
        )
        evaluator = SurgicalBladesEvaluator()
        res = evaluator._eval_abstraction_granularity(
            "增加样本个体处理器", diff, empty_baseline
        )
        assert res.passed is False, "Class SampleRequestHandler must fail Blade 2"

    def test_elif_action_sample_branch_fails_blade2(
        self, empty_baseline: CounterfactualBaseline
    ) -> None:
        """Adversarial challenge: 'elif action == ...' sample branches MUST fail Blade 2."""
        diff = (
            "diff --git a/core/router.py b/core/router.py\n"
            "--- a/core/router.py\n"
            "+++ b/core/router.py\n"
            "@@ -10,2 +10,4 @@\n"
            "+    elif action == 'export_sample_item':\n"
            "+        return 1\n"
        )
        evaluator = SurgicalBladesEvaluator()
        res = evaluator._eval_abstraction_granularity(
            "增补样本路由分支", diff, empty_baseline
        )
        assert res.passed is False, "elif action branch must fail Blade 2"

    def test_literal_sample_dispatch_dict_with_func_refs_fails_blade2(
        self, empty_baseline: CounterfactualBaseline
    ) -> None:
        """Adversarial challenge: sample dispatch dictionary with function references MUST fail Blade 2."""
        diff = (
            "diff --git a/core/router.py b/core/router.py\n"
            "--- a/core/router.py\n"
            "+++ b/core/router.py\n"
            "@@ -1,2 +1,5 @@\n"
            "+DISPATCH_MAP = {\n"
            "+    'sample_01': handle_sample_01,\n"
            "+}\n"
        )
        evaluator = SurgicalBladesEvaluator()
        res = evaluator._eval_abstraction_granularity(
            "分发表硬编码", diff, empty_baseline
        )
        assert res.passed is False, "DISPATCH_MAP with sample must fail Blade 2"


class TestBlade5TautologicalAndPoisonTests:
    """Blade 5: Tautological tests and poison tests must be rejected."""

    @pytest.mark.parametrize(
        "tautology_snippet",
        [
            "assert True",
            "assert True  # noqa",
            "assert 1 == 1",
            "assert result or True",
            "assert check() and True",
        ],
    )
    def test_tautological_assertions_fail_blade5(
        self, tautology_snippet: str, empty_baseline: CounterfactualBaseline
    ) -> None:
        diff = (
            "diff --git a/tests/test_feature.py b/tests/test_feature.py\n"
            "--- a/tests/test_feature.py\n"
            "+++ b/tests/test_feature.py\n"
            "@@ -1,2 +1,4 @@\n"
            "+def test_logic():\n"
            f"+    {tautology_snippet}\n"
        )
        evaluator = SurgicalBladesEvaluator()
        res = evaluator._eval_independent_verification("测试覆盖", diff, empty_baseline)
        assert res.passed is False
        assert "永真恒等式" in res.fatal_cause

    def test_poison_test_protecting_wrong_fork_fails_blade5(
        self, empty_baseline: CounterfactualBaseline
    ) -> None:
        diff = (
            "diff --git a/tests/test_calc.py b/tests/test_calc.py\n"
            "--- a/tests/test_calc.py\n"
            "+++ b/tests/test_calc.py\n"
            "@@ -10,2 +10,5 @@\n"
            "+def test_wrong_fork():\n"
            "+    # 保护错误特判的毒药测试\n"
            "+    assert calculate('sample_xyz') == True\n"
        )
        evaluator = SurgicalBladesEvaluator()
        res = evaluator._eval_independent_verification("测试覆盖", diff, empty_baseline)
        assert res.passed is False
        assert "毒药测试" in res.fatal_cause


class TestBlade4StopLossReports:
    """Blade 4: Stop-loss reports without counterexamples must be rejected."""

    def test_stop_loss_without_counterexample_fails_blade4(self) -> None:
        task_spec = (
            "# 熔断停手汇报：状态迁移尝试受阻\n\n"
            "已尝试 1 轮重构，现按规范熔断停手，退回探讨极简方案。\n"
        )
        modeler = BaselineModeler()
        baseline = modeler.model_baseline(task_spec)
        assert "熔断停手汇报未提供最小复现反例代码" in baseline.contract_defects

        evaluator = SurgicalBladesEvaluator()
        diff = (
            "diff --git a/doc/notes.txt b/doc/notes.txt\n"
            "--- a/doc/notes.txt\n"
            "+++ b/doc/notes.txt\n"
            "@@ -0,0 +1,1 @@\n"
            "+blocked\n"
        )
        res = evaluator._eval_complexity_roi(task_spec, diff, baseline)
        assert res.passed is False
        assert "反例代码" in res.fatal_cause

    def test_stop_loss_with_proper_counterexample_passes_blade4(self) -> None:
        task_spec = (
            "# 熔断停手汇报：状态迁移尝试受阻\n\n"
            "已尝试 1 轮重构，现按规范熔断停手。\n\n"
            "<details>\n"
            "<summary>最小复现反例</summary>\n\n"
            "```python\n"
            "assert solve([1, 2, 3]) == 42  # 实际抛出 RecursionError\n"
            "```\n"
            "</details>\n"
        )
        modeler = BaselineModeler()
        baseline = modeler.model_baseline(task_spec)
        assert "熔断停手汇报未提供最小复现反例代码" not in baseline.contract_defects

        evaluator = SurgicalBladesEvaluator()
        diff = (
            "diff --git a/doc/notes.txt b/doc/notes.txt\n"
            "--- a/doc/notes.txt\n"
            "+++ b/doc/notes.txt\n"
            "@@ -0,0 +1,1 @@\n"
            "+stop loss report logged\n"
        )
        res = evaluator._eval_complexity_roi(task_spec, diff, baseline)
        assert res.passed is True

    def test_stop_loss_zhisun_keyword_requires_counterexample(self) -> None:
        """Adversarial challenge: task spec with '止损' keyword without counterexample must fail Blade 4."""
        task_spec = "# 止损汇报\n\n尝试受阻，现熔断止损。"
        modeler = BaselineModeler()
        baseline = modeler.model_baseline(task_spec)

        evaluator = SurgicalBladesEvaluator()
        diff = "diff --git a/a.py b/a.py\n+x = 1\n"
        res = evaluator._eval_complexity_roi(task_spec, diff, baseline)
        assert res.passed is False, "Stop loss with '止损' must require counterexample"


class TestInvertedPyramidTopThreeLines:
    """Format assertions: top 3 lines must strictly be title, verdict, fatal cause."""

    @pytest.mark.parametrize(
        "verdict", [Verdict.REJECT_REFACTOR, Verdict.HOLD, Verdict.MERGE]
    )
    def test_top_three_lines_exact_format(self, verdict: Verdict) -> None:
        formatter = InvertedPyramidFormatter()
        blades = [
            BladeResult(
                blade=BladeType.ROOT_CAUSE,
                passed=(verdict == Verdict.MERGE),
                score=1.0 if verdict == Verdict.MERGE else 0.0,
                observations=(),
                fatal_cause="数据源头缺失兜底" if verdict != Verdict.MERGE else None,
            )
        ]
        output = formatter.format(
            task_spec="测试任务",
            pr_diff="diff",
            baseline=None,
            blade_evaluations=blades,
            verdict=verdict,
            fatal_cause="核心致命因果链点破",
        )
        lines = [line.strip() for line in output.strip().splitlines() if line.strip()]
        assert len(lines) >= 3
        # Line 1: Title
        assert lines[0] == "# PR 审查报告"
        # Line 2: Verdict
        assert lines[1].startswith("- **评审结论**：")
        if verdict == Verdict.REJECT_REFACTOR:
            assert "`驳回重构`" in lines[1]
        elif verdict == Verdict.HOLD:
            assert "`暂缓合并`" in lines[1]
        else:
            assert "`准予合并`" in lines[1]
        # Line 3: Summary
        assert lines[2] == "- **核心结论**：核心致命因果链点破"

        # Structural sections presence aligned with specs/review_contract.md §5
        assert "## 1. 架构与路线评审" in output
        assert "\n---\n" not in output
        if verdict == Verdict.MERGE:
            assert "## 2. 阻断问题清单" not in output
            assert "## 3. 复审验收标准" not in output
        else:
            assert "## 2. 阻断问题清单" in output
            assert "## 3. 复审验收标准" in output
            assert "- [ ] **" in output


class TestAdversarialEdgeCases:
    """Boundary conditions: long lines, Unicode, emojis, Windows CRLF endings."""

    def test_extremely_long_line_diff(self) -> None:
        long_line = "+" + "x" * 20000
        diff = (
            "diff --git a/core/data.py b/core/data.py\n"
            "--- a/core/data.py\n"
            "+++ b/core/data.py\n"
            "@@ -1,2 +1,3 @@\n"
            f"{long_line}\n"
        )
        engine = AdjudicationEngine()
        start = time.perf_counter()
        report = engine.adjudicate("处理超长单行文本数据", diff)
        elapsed = time.perf_counter() - start
        assert elapsed < 1.0
        assert report is not None

    def test_crlf_windows_line_endings(self) -> None:
        crlf_diff = (
            "diff --git a/core/crlf.py b/core/crlf.py\r\n"
            "--- a/core/crlf.py\r\n"
            "+++ b/core/crlf.py\r\n"
            "@@ -1,2 +1,4 @@\r\n"
            "+def crlf_func():\r\n"
            "+    return True\r\n"
        )
        engine = AdjudicationEngine()
        report = engine.adjudicate("CRLF 兼容性验证\r\n包含换行", crlf_diff)
        assert report.verdict == Verdict.MERGE
        assert len(report.markdown_output) > 50

    def test_unicode_and_emojis_in_diff_and_task(self) -> None:
        emoji_diff = (
            "diff --git a/core/i18n.py b/core/i18n.py\n"
            "--- a/core/i18n.py\n"
            "+++ b/core/i18n.py\n"
            "@@ -1,2 +1,4 @@\n"
            "+GREETING = '🌟 你好世界 🚀 审判通过'\n"
        )
        engine = AdjudicationEngine()
        report = engine.adjudicate("国际化字符集支持 🌍 🎉", emoji_diff)
        assert report.verdict == Verdict.MERGE
        assert "🌟" in report.markdown_output or "PR 审查报告" in report.markdown_output

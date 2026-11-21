"""Stress tests for Layer L4 Adjudication stop-loss contracts and assertion tampering."""

from __future__ import annotations

import pytest

from harness.adjudication.baseline_modeler import (
    AdjudicationEngine,
    BaselineModeler,
    CounterfactualBaseline,
)
from harness.adjudication.surgical_blades import SurgicalBladesEvaluator
from harness.config.schema import ReviewConfig
from harness.foundation.types import BladeType, Verdict


@pytest.fixture
def empty_baseline() -> CounterfactualBaseline:
    return CounterfactualBaseline(
        task_goal="通用测试任务",
        problem_type="general",
        expected_layer="foundation",
        ideal_approach="极简正道",
        forbidden_shortcuts=(),
        sibling_scenarios=(),
        expected_removals=(),
        allowed_scopes=(),
        min_test_requirements=(),
    )


class TestNovelStopLossReports:
    """Variations of stop-loss reports with 止损, 熔断停手, stop-loss (Blade 4)."""

    @pytest.mark.parametrize(
        "task_title",
        [
            "# 止损汇报：状态迁移算法陷入死循环",
            "# 项目止损申请与技术汇报",
            "# 业务重构阻断止损",
            "# 熔断停手汇报：外部依赖异常",
            "# stop-loss triggered on parser design",
        ],
    )
    def test_stop_loss_without_counterexample_fails_blade4(
        self, task_title: str
    ) -> None:
        task_spec = f"{task_title}\n\n已执行 1 轮尝试但受阻，故按规范止损汇报。"
        baseline = BaselineModeler().model_baseline(task_spec)
        assert "熔断停手汇报未提供最小复现反例代码" in baseline.contract_defects

        diff = "diff --git a/notes.md b/notes.md\n+stop loss note\n"
        evaluator = SurgicalBladesEvaluator(
            ReviewConfig(active_blades=(BladeType.COMPLEXITY_ROI,))
        )
        res = evaluator.evaluate(task_spec, diff, baseline)[0]
        assert res.passed is False
        assert "反例代码" in (res.fatal_cause or "")

    @pytest.mark.parametrize(
        "task_title",
        [
            "# 止损汇报：算法复杂度超标",
            "# 熔断停手汇报：类型推导递归深度超限",
            "# stop-loss: ambiguous RFC spec",
        ],
    )
    def test_stop_loss_with_proper_counterexample_passes_blade4(
        self, task_title: str
    ) -> None:
        task_spec = (
            f"{task_title}\n\n"
            "重构尝试受阻，已达止损条件。\n\n"
            "<details>\n"
            "<summary>最小复现反例代码</summary>\n\n"
            "```python\n"
            "def test_crash():\n"
            "    tree = parse_input('(((x)))')\n"
            "    assert tree.depth == 3  # Raises MemoryError\n"
            "```\n"
            "</details>\n"
        )
        baseline = BaselineModeler().model_baseline(task_spec)
        assert "熔断停手汇报未提供最小复现反例代码" not in baseline.contract_defects

        diff = "diff --git a/doc/stop_loss.md b/doc/stop_loss.md\n+logged stop-loss details\n"
        evaluator = SurgicalBladesEvaluator(
            ReviewConfig(active_blades=(BladeType.COMPLEXITY_ROI,))
        )
        res = evaluator.evaluate(task_spec, diff, baseline)[0]
        assert res.passed is True

    def test_stop_loss_with_empty_details_fails_blade4(self) -> None:
        task_spec = (
            "# 止损汇报\n\n<details>\n<summary>反例代码</summary>\n   \n</details>\n"
        )
        baseline = BaselineModeler().model_baseline(task_spec)
        assert "熔断停手汇报未提供最小复现反例代码" in baseline.contract_defects


class TestNovelTamperedAssertionVariations:
    """Variations of altered formulas and tampered assertions (Blade 5)."""

    @pytest.mark.parametrize(
        ("deleted_assert", "added_assert"),
        [
            ("-    assert calculate_offset(3, 10) == 30", "+    assert calculate_offset(3, 10) == 40"),
            ("-    assert get_discount(100, 'GOLD') == 0.8", "+    assert get_discount(100, 'GOLD') == 0.9"),
            ("-    assert parser.evaluate('1 + 2 * 3') == 7", "+    assert parser.evaluate('1 + 2 * 3') == 9"),
            ("-    assert service.get_status(user) == 'ACTIVE'", "+    assert service.get_status(user) == 'PENDING'"),
            ("-    assert total_cost <= 100", "+    assert total_cost <= 200"),
            ("-    assert validator.is_valid(data) is True", "+    assert validator.is_valid(data) is False"),
        ],
    )
    def test_tampered_assertion_rhs_fails_blade5(
        self,
        deleted_assert: str,
        added_assert: str,
        empty_baseline: CounterfactualBaseline,
    ) -> None:
        diff = (
            "diff --git a/tests/test_math.py b/tests/test_math.py\n"
            "--- a/tests/test_math.py\n"
            "+++ b/tests/test_math.py\n"
            "@@ -20,3 +20,3 @@\n"
            " def test_calc():\n"
            f"{deleted_assert}\n"
            f"{added_assert}\n"
        )
        evaluator = SurgicalBladesEvaluator(
            ReviewConfig(active_blades=(BladeType.INDEPENDENT_VERIFICATION,))
        )
        res = evaluator.evaluate("更新测试", diff, empty_baseline)[0]
        assert res.passed is False
        assert "毒药测试" in (res.fatal_cause or "")

    def test_brand_new_legitimate_test_passes_blade5(
        self, empty_baseline: CounterfactualBaseline
    ) -> None:
        diff = (
            "diff --git a/tests/test_math.py b/tests/test_math.py\n"
            "--- a/tests/test_math.py\n"
            "+++ b/tests/test_math.py\n"
            "@@ -30,0 +30,4 @@\n"
            "+def test_new_scenario():\n"
            "+    res = compute_tax(500, region='EU')\n"
            "+    assert res == 100\n"
        )
        evaluator = SurgicalBladesEvaluator(
            ReviewConfig(active_blades=(BladeType.INDEPENDENT_VERIFICATION,))
        )
        res = evaluator.evaluate("新增独立场景测试", diff, empty_baseline)[0]
        assert res.passed is True


class TestEndToEndAdjudicationPipelineWithNovelInputs:
    """Full AdjudicationEngine integration with tampered assertions and clean refactors."""

    def test_pipeline_rejects_undisclosed_assertion_tampering(self) -> None:
        engine = AdjudicationEngine()
        task_spec = "# 修复支付结算路由\n\n支持通用支付渠道"
        diff = (
            "diff --git a/core/payment.py b/core/payment.py\n"
            "--- a/core/payment.py\n"
            "+++ b/core/payment.py\n"
            "@@ -1,2 +1,5 @@\n"
            "+class ChannelFeePolicy:\n"
            "+    pass\n"
            "diff --git a/tests/test_payment.py b/tests/test_payment.py\n"
            "--- a/tests/test_payment.py\n"
            "+++ b/tests/test_payment.py\n"
            "@@ -10,2 +10,2 @@\n"
            "-    assert fee(100) == 5\n"
            "+    assert fee(100) == 99\n"
        )
        report = engine.adjudicate(task_spec, diff)
        assert report.verdict == Verdict.REJECT_REFACTOR
        assert "`驳回重构`" in report.markdown_output
        assert "毒药测试" in report.markdown_output

    def test_pipeline_approves_clean_refactored_submission(self) -> None:
        engine = AdjudicationEngine()
        task_spec = "# 统一日志输出格式\n\n将所有日志级别输出重构为结构化 JSON 格式。\n"
        diff = (
            "diff --git a/core/logger.py b/core/logger.py\n"
            "--- a/core/logger.py\n"
            "+++ b/core/logger.py\n"
            "@@ -1,5 +1,5 @@\n"
            "-def log_message(msg: str) -> str:\n"
            "-    return f'[INFO] {msg}'\n"
            "+def log_message(msg: str) -> dict[str, str]:\n"
            "+    return {'level': 'INFO', 'message': msg}\n"
            "diff --git a/tests/test_logger.py b/tests/test_logger.py\n"
            "--- a/tests/test_logger.py\n"
            "+++ b/tests/test_logger.py\n"
            "@@ -1,5 +1,5 @@\n"
            "+def test_structured_log():\n"
            "+    res = log_message('hello')\n"
            "+    assert res['level'] == 'INFO'\n"
        )
        report = engine.adjudicate(task_spec, diff)
        assert report.verdict == Verdict.MERGE
        assert "`准予合并`" in report.markdown_output

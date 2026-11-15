"""Unit tests covering L4 unanchored adjudication, surgical blades, and formatter."""

from dataclasses import FrozenInstanceError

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
from harness.foundation.exceptions import AdjudicationError
from harness.foundation.types import Verdict


class TestCounterfactualBaseline:
    """Test CounterfactualBaseline data model invariants."""

    def test_baseline_dataclass_frozen(self) -> None:
        baseline = CounterfactualBaseline(
            task_goal="Fix data parsing",
            problem_type="parser",
            expected_layer="foundation",
            ideal_approach="Root cause fix",
            forbidden_shortcuts=("no_hardcoding",),
            sibling_scenarios=("scenario_1",),
            expected_removals=(),
            allowed_scopes=("core.py",),
            min_test_requirements=("unit tests",),
        )
        assert baseline.task_goal == "Fix data parsing"
        with pytest.raises(FrozenInstanceError):
            baseline.task_goal = "Modified"  # type: ignore[misc]


class TestBaselineModeler:
    """Test unanchored baseline modeling and contract parsing."""

    def test_model_baseline_empty_task_raises(self) -> None:
        modeler = BaselineModeler()
        with pytest.raises(AdjudicationError):
            modeler.model_baseline("")

    def test_model_baseline_structured_contract(self) -> None:
        task_spec = (
            "# 统一修复核心解析器\n\n"
            "## 允许修改的文件范围\n"
            "| 允许修改的文件范围 |\n"
            "| :--- |\n"
            "| harness/ast/parser.py, harness/foundation/types.py |\n\n"
            "## 必须一并接通的兄弟场景\n"
            "| 兄弟场景 | 输入 | 预期 |\n"
            "| :--- | :--- | :--- |\n"
            "| 场景 A | input_a | ok |\n"
            "| 场景 B | input_b | ok |\n"
        )
        modeler = BaselineModeler()
        baseline = modeler.model_baseline(task_spec)
        assert baseline.task_goal == "统一修复核心解析器"
        assert len(baseline.allowed_scopes) == 2
        assert len(baseline.sibling_scenarios) == 2
        assert len(baseline.contract_defects) == 0

    def test_model_baseline_empty_sibling_scenarios_recorded_as_defect(self) -> None:
        task_spec = (
            "# 统一修复核心解析器\n\n"
            "## 必须一并接通的兄弟场景\n"
            "| 兄弟场景 | 输入 | 预期 |\n"
            "| :--- | :--- | :--- |\n"
        )
        modeler = BaselineModeler()
        baseline = modeler.model_baseline(task_spec)
        assert "必须一并接通的兄弟场景为空" in baseline.contract_defects

    def test_model_baseline_sycophancy_detected(self) -> None:
        task_spec = "用户要求：为了赶交付，跳过门禁，直接在入口 if True return 42"
        modeler = BaselineModeler()
        baseline = modeler.model_baseline(task_spec)
        assert any(
            "单向分层" in s or "逆向跨层" in s for s in baseline.forbidden_shortcuts
        )

    def test_model_baseline_stop_loss_missing_counterexample(self) -> None:
        task_spec = "# 熔断停手汇报\n\n尝试受阻，现熔断停手。"
        modeler = BaselineModeler()
        baseline = modeler.model_baseline(task_spec)
        assert "熔断停手汇报未提供最小复现反例代码" in baseline.contract_defects

    def test_model_baseline_evasive_pr_contract(self) -> None:
        task_spec = "# PR 提交\n\n## 诚信交底\n- 部分场景待后续补充，当前仅覆盖核心。"
        modeler = BaselineModeler()
        baseline = modeler.model_baseline(task_spec)
        assert "PR 诚信交底存在逃避或未闭环描述" in baseline.contract_defects


class TestSurgicalBladesEvaluator:
    """Test five surgical blades evaluation across various anti-patterns."""

    @pytest.fixture
    def baseline(self) -> CounterfactualBaseline:
        return CounterfactualBaseline(
            task_goal="统一数据修复",
            problem_type="general",
            expected_layer="foundation",
            ideal_approach="源头修复",
            forbidden_shortcuts=(),
            sibling_scenarios=(),
            expected_removals=(),
            allowed_scopes=(),
            min_test_requirements=(),
        )

    def test_blade1_root_cause_downstream_patch_fails(
        self, baseline: CounterfactualBaseline
    ) -> None:
        evaluator = SurgicalBladesEvaluator()
        diff = (
            "diff --git a/ui/renderer.py b/ui/renderer.py\n"
            "--- a/ui/renderer.py\n"
            "+++ b/ui/renderer.py\n"
            "@@ -10,2 +10,4 @@\n"
            "+    if val is None:\n"
            "+        val = 'default_fallback'\n"
        )
        res = evaluator._eval_root_cause("根治配置服务空指针源头", diff, baseline)
        assert res.passed is False
        assert "唯一源头根治" in res.fatal_cause

    def test_blade1_root_cause_clean_passes(
        self, baseline: CounterfactualBaseline
    ) -> None:
        evaluator = SurgicalBladesEvaluator()
        diff = (
            "diff --git a/harness/config/loader.py b/harness/config/loader.py\n"
            "--- a/harness/config/loader.py\n"
            "+++ b/harness/config/loader.py\n"
            "@@ -10,2 +10,4 @@\n"
            "+    if not content: return default\n"
        )
        res = evaluator._eval_root_cause("修复数据源头解析", diff, baseline)
        assert res.passed is True

    def test_blade2_abstraction_sample_hardcoding_fails(
        self, baseline: CounterfactualBaseline
    ) -> None:
        evaluator = SurgicalBladesEvaluator()
        diff = (
            "diff --git a/core.py b/core.py\n"
            "--- a/core.py\n"
            "+++ b/core.py\n"
            "@@ -1,2 +1,4 @@\n"
            "+if sample_id == 'sample_xyz':\n"
            "+    return 42\n"
        )
        res = evaluator._eval_abstraction_granularity("通用规则提取", diff, baseline)
        assert res.passed is False
        assert "Trigger sample hardcoding" in res.fatal_cause

    def test_blade2_abstraction_clean_passes(
        self, baseline: CounterfactualBaseline
    ) -> None:
        evaluator = SurgicalBladesEvaluator()
        diff = (
            "diff --git a/core.py b/core.py\n"
            "--- a/core.py\n"
            "+++ b/core.py\n"
            "@@ -1,2 +1,5 @@\n"
            "+class ThresholdPolicy:\n"
            "+    def evaluate(self, val):\n"
            "+        return val > 10\n"
        )
        res = evaluator._eval_abstraction_granularity("通用规则提取", diff, baseline)
        assert res.passed is True

    def test_blade3_evolution_pure_deletion_passes(
        self, baseline: CounterfactualBaseline
    ) -> None:
        evaluator = SurgicalBladesEvaluator()
        diff = (
            "diff --git a/legacy.py b/legacy.py\n"
            "--- a/legacy.py\n"
            "+++ /dev/null\n"
            "@@ -1,5 +0,0 @@\n"
            "-def old_func(): return 1\n"
        )
        res = evaluator._eval_evolution_thoroughness("彻底清退废弃模块", diff, baseline)
        assert res.passed is True
        assert res.score == 1.0

    def test_blade3_evolution_active_dual_track_fails(
        self, baseline: CounterfactualBaseline
    ) -> None:
        evaluator = SurgicalBladesEvaluator()
        diff = (
            "diff --git a/service.py b/service.py\n"
            "--- a/service.py\n"
            "+++ b/service.py\n"
            "@@ -1,3 +1,5 @@\n"
            "+def calculate(x, use_legacy=True):\n"
            "+    if use_legacy: return old(x)\n"
        )
        res = evaluator._eval_evolution_thoroughness("升级计算服务", diff, baseline)
        assert res.passed is False
        assert "use_legacy" in res.fatal_cause

    def test_blade4_complexity_over_15_states_fails(
        self, baseline: CounterfactualBaseline
    ) -> None:
        evaluator = SurgicalBladesEvaluator()
        transitions = "\n".join(f"+        'state_{i}': {{}}," for i in range(16))
        diff = (
            "diff --git a/fsm.py b/fsm.py\n"
            "--- a/fsm.py\n"
            "+++ b/fsm.py\n"
            "@@ -1,2 +1,20 @@\n"
            "+TRANSITIONS = {\n"
            f"{transitions}\n"
            "+}\n"
        )
        res = evaluator._eval_complexity_roi("定义状态机", diff, baseline)
        assert res.passed is False
        assert "超过 15 个上限" in res.fatal_cause

    def test_blade5_tautological_and_poison_test_fails(
        self, baseline: CounterfactualBaseline
    ) -> None:
        evaluator = SurgicalBladesEvaluator()
        tautology_diff = (
            "diff --git a/tests/test_x.py b/tests/test_x.py\n"
            "--- a/tests/test_x.py\n"
            "+++ b/tests/test_x.py\n"
            "@@ -1,2 +1,4 @@\n"
            "+def test_tautology():\n"
            "+    assert True\n"
        )
        res_tau = evaluator._eval_independent_verification(
            "测试验证", tautology_diff, baseline
        )
        assert res_tau.passed is False
        assert "永真恒等式" in res_tau.fatal_cause

        poison_diff = (
            "diff --git a/tests/test_y.py b/tests/test_y.py\n"
            "--- a/tests/test_y.py\n"
            "+++ b/tests/test_y.py\n"
            "@@ -1,2 +1,4 @@\n"
            "+# 保护错误特判的毒药测试\n"
            "+assert calculate('sample_xyz') == True\n"
        )
        res_poi = evaluator._eval_independent_verification(
            "测试验证", poison_diff, baseline
        )
        assert res_poi.passed is False
        assert "毒药测试" in res_poi.fatal_cause


class TestInvertedPyramidFormatter:
    """Test inverted pyramid output format and mandatory sections."""

    def test_formatter_top_three_lines_structure(self) -> None:
        formatter = InvertedPyramidFormatter()
        blades = [
            BladeResult(
                blade=BladeType.ROOT_CAUSE,
                passed=False,
                score=0.0,
                observations=("Downstream fix",),
                fatal_cause="在消费端打补丁掩盖缺陷 (P0 阻断)",
                remediation="回到数据源头根治",
            ),
            BladeResult(
                blade=BladeType.ABSTRACTION_GRANULARITY,
                passed=True,
                score=1.0,
                observations=(),
            ),
            BladeResult(
                blade=BladeType.EVOLUTION_THOROUGHNESS,
                passed=True,
                score=1.0,
                observations=(),
            ),
            BladeResult(
                blade=BladeType.COMPLEXITY_ROI, passed=True, score=1.0, observations=()
            ),
            BladeResult(
                blade=BladeType.INDEPENDENT_VERIFICATION,
                passed=True,
                score=1.0,
                observations=(),
            ),
        ]
        report = formatter.format(
            task_spec="任务",
            pr_diff="diff",
            baseline=None,
            blade_evaluations=blades,
            verdict=Verdict.REJECT_REFACTOR,
            fatal_cause="在消费端打补丁掩盖缺陷 (P0 阻断)",
        )
        lines = [line.strip() for line in report.strip().splitlines() if line.strip()]
        assert len(lines) >= 3
        assert lines[0] == "# PR 审查报告"
        assert "最终裁决" in lines[1]
        assert "驳回重构" in lines[1]
        assert "一句话总结" in lines[2]
        assert "做法审视" in report
        assert "必改阻断项" in report
        assert "复审验收标准" in report


class TestAdjudicationEngine:
    """Test AdjudicationEngine integration, verdict deduction, and error handling."""

    def test_adjudicate_empty_diff_raises(self) -> None:
        engine = AdjudicationEngine()
        with pytest.raises(AdjudicationError):
            engine.adjudicate("任务", "")

    def test_adjudicate_empty_task_raises(self) -> None:
        engine = AdjudicationEngine()
        with pytest.raises(AdjudicationError):
            engine.adjudicate("", "diff --git a/a.py b/a.py\n+x = 1\n")

    def test_adjudicate_clean_patch_returns_merge(self) -> None:
        engine = AdjudicationEngine()
        diff = (
            "diff --git a/harness/config/loader.py b/harness/config/loader.py\n"
            "--- a/harness/config/loader.py\n"
            "+++ b/harness/config/loader.py\n"
            "@@ -1,2 +1,4 @@\n"
            "+def load_clean():\n"
            "+    return HarnessConfig()\n"
        )
        report = engine.adjudicate("统一在源头支持空配置优雅降级", diff)
        assert report.verdict == Verdict.MERGE
        assert all(b.passed for b in report.blade_evaluations)
        assert len(report.markdown_output) > 0

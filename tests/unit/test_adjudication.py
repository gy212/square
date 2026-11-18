"""Unit tests covering L4 unanchored adjudication, surgical blades, and formatter."""

from dataclasses import FrozenInstanceError

import pytest

from harness.adjudication.baseline_modeler import (
    AdjudicationEngine,
    BaselineModeler,
    CounterfactualBaseline,
)
from harness.adjudication.contract_parser import (
    extract_comparison_rows,
    extract_contract_field,
    extract_contract_items,
    extract_scope_paths,
    is_none_declaration,
    path_matches_scope,
    strip_contract_field,
    validate_pr_title,
)
from harness.adjudication.diff_inspector import (
    analyze_test_diff,
    split_diff_blocks,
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
            "## 摘要\n\n"
            "统一修复核心解析器\n\n"
            "- **问题类别**：`公共逻辑缺陷`\n"
            "- **归属模块**：`harness/ast/parser.py`\n"
            "- **关联事项**：无\n\n"
            "## 2. 架构归属与影响范围\n\n"
            "- **目标公共层**：`harness/ast/parser.py`, `harness/foundation/types.py`\n"
            "- **同级影响范围**：场景 A、场景 B\n"
            "- **待移除旧路径**：`legacy_parse_branch`\n\n"
            "## 3. 预期行为对照\n\n"
            "| 验证场景 | 当前表现 | 预期表现 |\n"
            "| :--- | :--- | :--- |\n"
            "| **触发场景**：input_a | 报错 | ok |\n"
            "| **同级场景**：input_b | 报错 | ok |\n"
        )
        modeler = BaselineModeler()
        baseline = modeler.model_baseline(task_spec)
        assert baseline.task_goal == "统一修复核心解析器"
        assert baseline.problem_type == "公共逻辑缺陷"
        assert baseline.allowed_scopes == (
            "harness/ast/parser.py",
            "harness/foundation/types.py",
        )
        assert baseline.sibling_scenarios == ("场景 A", "场景 B")
        assert baseline.expected_removals == ("legacy_parse_branch",)
        assert len(baseline.contract_defects) == 0

    def test_model_baseline_empty_sibling_scenarios_recorded_as_defect(self) -> None:
        task_spec = (
            "## 摘要\n\n"
            "统一修复核心解析器\n\n"
            "## 2. 架构归属与影响范围\n\n"
            "- **目标公共层**：`harness/ast/parser.py`\n"
            "- **同级影响范围**：无\n"
            "- **待移除旧路径**：无\n"
        )
        modeler = BaselineModeler()
        baseline = modeler.model_baseline(task_spec)
        assert "同级影响范围为空" in baseline.contract_defects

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
        task_spec = (
            "## 摘要\n\n"
            "提交核心变更。\n\n"
            "## 1. 架构变更与清理\n\n"
            "- **根因修改位置**：`harness/config/loader.py`\n"
            "- **同级场景覆盖**：YAML\n"
            "- **已移除旧路径**：无\n"
            "- **未覆盖项与保留分支**：部分场景待后续补充，当前仅覆盖核心。\n"
        )
        modeler = BaselineModeler()
        baseline = modeler.model_baseline(task_spec)
        assert "PR 未覆盖项与保留分支说明存在逃避或未闭环描述" in baseline.contract_defects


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

    def test_blade5_replaced_test_poison_disclosure_validation(
        self, baseline: CounterfactualBaseline
    ) -> None:
        evaluator = SurgicalBladesEvaluator()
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
        dishonest_spec = (
            "## 3. 测试与验证说明\n\n"
            "- **变更测试断言说明**：无\n"
        )
        res_dishonest = evaluator._eval_independent_verification(
            dishonest_spec, replaced_diff, baseline
        )
        assert res_dishonest.passed is False

        valid_spec = (
            "## 3. 测试与验证说明\n\n"
            "- **变更测试断言说明**：原 test_old_fake_protocol -> 现 test_real_host_protocol："
            "原断言为何不合理：原测试属于保护自造假协议的毒药测试；现新断言已对齐真实业务语义。\n"
        )
        res_valid = evaluator._eval_independent_verification(
            valid_spec, replaced_diff, baseline
        )
        assert res_valid.passed is True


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
            pr_diff="diff --git a/ui/view.py b/ui/view.py\n+x = 1\n",
            baseline=None,
            blade_evaluations=blades,
            verdict=Verdict.REJECT_REFACTOR,
            fatal_cause="在消费端打补丁掩盖缺陷 (P0 阻断)",
        )
        lines = [line.strip() for line in report.strip().splitlines() if line.strip()]
        assert len(lines) >= 3
        assert lines[0] == "# PR 审查报告"
        assert lines[1] == "- **评审结论**：`驳回重构`"
        assert lines[2] == "- **核心结论**：在消费端打补丁掩盖缺陷 (P0 阻断)"
        assert "## 1. 架构与路线评审" in report
        assert "| 评审维度 | 当前方案缺陷 | 建议重构方案 |" in report
        assert "## 2. 阻断问题清单" in report
        assert "### [P0-1]" in report
        assert "- **代码位置**：`ui/view.py`" in report
        assert "- **问题本质**：" in report
        assert "- **复现对比**：" in report
        assert "- **修复方案**：" in report
        assert "- **测试缺口**：" in report
        assert "## 3. 复审验收标准" in report
        assert "- [ ] **" in report
        assert "改完满足这几条即可过" not in report
        assert "\n---\n" not in report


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

    def test_none_declaration_with_reason_variants_pass_adjudication(self) -> None:
        from harness.adjudication.contract_parser import (
            extract_contract_items,
            is_none_declaration,
        )

        for valid_none in (
            "无，本次仅新增单元测试",
            "无 —— 本次为全新模块",
            "无-纯新增能力",
            "暂无：无历史遗留分支",
            "`无`，仅新增测试",
        ):
            assert is_none_declaration(valid_none) is True

        for non_none in ("无效分支", "无法复现", "无测试覆盖", "none_handler"):
            assert is_none_declaration(non_none) is False

        pr_spec = (
            "## 摘要\n\n"
            "在 `load_config` 解析源头统一支持空文件默认配置，同步覆盖 YAML 与 JSON。\n\n"
            "## 1. 架构变更与清理\n\n"
            "- **根因修改位置**：`harness/config/loader.py`\n"
            "- **同级场景覆盖**：空 YAML、空 JSON\n"
            "- **已移除旧路径**：无，本次为全新模块\n"
            "- **未覆盖项与保留分支**：无 —— 本地入口已完整交付\n\n"
            "## 3. 测试与验证说明\n\n"
            "- **变更测试断言说明**：无，本次仅新增单元测试\n"
        )
        found, items = extract_contract_items(pr_spec, "已移除旧路径")
        assert found is True
        assert items == []

        diff = (
            "diff --git a/harness/config/loader.py b/harness/config/loader.py\n"
            "--- a/harness/config/loader.py\n"
            "+++ b/harness/config/loader.py\n"
            "@@ -1,2 +1,4 @@\n"
            "+def load_clean():\n"
            "+    return HarnessConfig()\n"
            "diff --git a/tests/unit/test_loader.py b/tests/unit/test_loader.py\n"
            "--- a/tests/unit/test_loader.py\n"
            "+++ b/tests/unit/test_loader.py\n"
            "@@ -1,2 +1,6 @@\n"
            "+def test_empty_yaml_and_json():\n"
            "+    assert load_clean() == HarnessConfig()\n"
        )
        report = AdjudicationEngine().adjudicate(pr_spec, diff)
        assert report.verdict == Verdict.MERGE

    def test_issue_template_with_html_comments_and_no_old_path_merges(self) -> None:
        issue_spec = (
            "## 摘要\n"
            "<!-- 用一两句话说明现象与根因，严禁预设全量替换等提示词污染 -->\n"
            "配置解析源头统一处理空文件输入。\n\n"
            "- **问题类别**：`公共逻辑缺陷`\n"
            "- **归属模块**：`harness/config/loader.py`\n\n"
            "## 2. 架构归属与影响范围\n"
            "- **目标公共层**：`harness/config/loader.py`\n"
            "- **同级影响范围**：空 YAML、空 JSON\n"
            "- **待移除旧路径**：无\n\n"
            "## 4. 验收标准\n"
            "- [ ] **范围收敛与清理**：空 YAML 与空 JSON 全部接入生效，并移除 无。\n"
        )
        diff = (
            "diff --git a/harness/config/loader.py b/harness/config/loader.py\n"
            "--- a/harness/config/loader.py\n"
            "+++ b/harness/config/loader.py\n"
            "@@ -1,2 +1,4 @@\n"
            "+def load_clean():\n"
            "+    return HarnessConfig()\n"
        )
        engine = AdjudicationEngine()
        report = engine.adjudicate(issue_spec, diff)
        assert report.verdict == Verdict.MERGE

        issue_requiring_removal = issue_spec.replace(
            "- **待移除旧路径**：无",
            "- **待移除旧路径**：`legacy_yaml_fallback`",
        )
        reject_report = engine.adjudicate(issue_requiring_removal, diff)
        assert reject_report.verdict == Verdict.REJECT_REFACTOR

    def test_markdown_colon_inside_bold_and_inline_pipe_table_variants(self) -> None:
        from harness.adjudication.contract_parser import (
            extract_comparison_rows,
            extract_contract_field,
        )

        variant_doc = (
            "## 2. 架构归属与影响范围\n\n"
            "- **目标公共层：** `harness/config/loader.py`\n"
            "- **同级影响范围:** 空 YAML、空 JSON\n\n"
            "## 3. 预期行为对照\n\n"
            "| **验证场景** | **变更前表现** | **变更后表现** |\n"
            "| :--- | :--- | :--- |\n"
            "| **触发场景**：`a | b` 管道配置 | 抛出 `ValueError \\| KeyError` | 返回 `['a', 'b']` |\n"
            "| **同级场景**：转义竖线 \\| 输入 | 解析截断 | 完整保留 |\n"
        )
        found_scope, raw_scope = extract_contract_field(variant_doc, "目标公共层")
        assert found_scope is True
        assert "harness/config/loader.py" in raw_scope

        found_sib, raw_sib = extract_contract_field(
            variant_doc, "同级影响范围"
        )
        assert found_sib is True
        assert "空 YAML" in raw_sib

        rows = extract_comparison_rows(variant_doc)
        assert len(rows) == 2
        assert "`a | b`" in rows[0][0]
        assert rows[1][2] == "完整保留"

    def test_dotted_and_fallback_scopes_and_ast_boundary(self) -> None:
        """Dotted module scopes, root module fallback, and short 'ast' name enforce exact boundaries."""
        dotted_issue = (
            "## 摘要\n\n修复配置加载。\n\n"
            "## 2. 架构归属与影响范围\n\n"
            "- **目标公共层**：`harness.config.loader`\n"
            "- **同级影响范围**：YAML、JSON\n"
            "- **待移除旧路径**：无\n"
        )
        baseline_dotted = BaselineModeler().model_baseline(dotted_issue)
        assert baseline_dotted.allowed_scopes == ("harness/config/loader",)

        diff_loader = (
            "diff --git a/harness/config/loader.py b/harness/config/loader.py\n"
            "--- a/harness/config/loader.py\n+++ b/harness/config/loader.py\n"
            "@@ -1,2 +1,3 @@\n+# fix\n"
        )
        diff_cli = (
            "diff --git a/harness/cli/entrypoint.py b/harness/cli/entrypoint.py\n"
            "--- a/harness/cli/entrypoint.py\n+++ b/harness/cli/entrypoint.py\n"
            "@@ -1,2 +1,3 @@\n+# out of scope\n"
        )
        engine = AdjudicationEngine()
        assert engine.adjudicate(dotted_issue, diff_loader).verdict == Verdict.MERGE
        assert engine.adjudicate(dotted_issue, diff_cli).verdict == Verdict.REJECT_REFACTOR

        pkg_issue = dotted_issue.replace("harness.config.loader", "harness.config")
        diff_schema = (
            "diff --git a/harness/config/schema.py b/harness/config/schema.py\n"
            "--- a/harness/config/schema.py\n+++ b/harness/config/schema.py\n"
            "@@ -1,2 +1,3 @@\n+# schema fix\n"
        )
        assert engine.adjudicate(pkg_issue, diff_schema).verdict == Verdict.MERGE

        fallback_issue = (
            "## 摘要\n\n修复配置加载。\n\n"
            "- **归属模块**：`harness/config/loader.py`\n"
            "- **同级影响范围**：YAML、JSON\n- **待移除旧路径**：无\n"
        )
        assert BaselineModeler().model_baseline(fallback_issue).allowed_scopes == (
            "harness/config/loader.py",
        )
        assert engine.adjudicate(fallback_issue, diff_cli).verdict == Verdict.REJECT_REFACTOR

        ast_issue = dotted_issue.replace("harness.config.loader", "ast")
        diff_ast = (
            "diff --git a/harness/ast/standard_parser.py b/harness/ast/standard_parser.py\n"
            "--- a/harness/ast/standard_parser.py\n+++ b/harness/ast/standard_parser.py\n"
            "@@ -1,2 +1,3 @@\n+# parser fix\n"
        )
        diff_fast_runner = (
            "diff --git a/harness/cli/fast_runner.py b/harness/cli/fast_runner.py\n"
            "--- a/harness/cli/fast_runner.py\n+++ b/harness/cli/fast_runner.py\n"
            "@@ -1,2 +1,3 @@\n+# unrelated cli\n"
        )
        assert engine.adjudicate(ast_issue, diff_ast).verdict == Verdict.MERGE
        bad_ast = engine.adjudicate(ast_issue, diff_fast_runner)
        assert bad_ast.verdict == Verdict.REJECT_REFACTOR
        assert "fast_runner.py" in bad_ast.fatal_cause

    def test_prod_scope_with_test_contract_rule_allows_accompanying_unit_test(
        self,
    ) -> None:
        """Production scope naming test_contract_rule.py still permits accompanying unit tests."""
        issue = (
            "## 摘要\n\n加固测试契约规则。\n\n## 2. 架构归属与影响范围\n\n"
            "- **目标公共层**：`harness/rules/test_contract_rule.py`\n"
            "- **同级影响范围**：私有导入、恒真断言\n- **待移除旧路径**：无\n"
        )
        diff = (
            "diff --git a/harness/rules/test_contract_rule.py b/harness/rules/test_contract_rule.py\n"
            "--- a/harness/rules/test_contract_rule.py\n+++ b/harness/rules/test_contract_rule.py\n"
            "@@ -1,2 +1,3 @@\n+# harden rule\n"
            "diff --git a/tests/unit/test_test_contract_rule.py b/tests/unit/test_test_contract_rule.py\n"
            "--- a/tests/unit/test_test_contract_rule.py\n+++ b/tests/unit/test_test_contract_rule.py\n"
            "@@ -1,2 +1,5 @@\n+def test_hardened():\n+    assert check_rule() == []\n"
        )
        assert AdjudicationEngine().adjudicate(issue, diff).verdict == Verdict.MERGE

    def test_expected_removals_requires_actual_identifier_deletion(self) -> None:
        """Unrelated TIMEOUT deletion fails when expected_removals requires legacy_yaml_fallback."""
        issue = (
            "## 摘要\n\n移除旧配置回退逻辑。\n\n## 2. 架构归属与影响范围\n\n"
            "- **目标公共层**：`harness/config/loader.py`\n"
            "- **同级影响范围**：YAML、JSON\n- **待移除旧路径**：`legacy_yaml_fallback`\n"
        )
        unrelated_diff = (
            "diff --git a/harness/config/loader.py b/harness/config/loader.py\n"
            "--- a/harness/config/loader.py\n+++ b/harness/config/loader.py\n"
            "@@ -1,3 +1,3 @@\n-TIMEOUT = 30\n+TIMEOUT = 60\n"
        )
        real_removal_diff = (
            "diff --git a/harness/config/loader.py b/harness/config/loader.py\n"
            "--- a/harness/config/loader.py\n+++ b/harness/config/loader.py\n"
            "@@ -1,4 +1,3 @@\n-def legacy_yaml_fallback():\n-    return None\n"
            "+def load_default():\n+    return HarnessConfig()\n"
        )
        engine = AdjudicationEngine()
        assert engine.adjudicate(issue, unrelated_diff).verdict == Verdict.REJECT_REFACTOR
        assert engine.adjudicate(issue, real_removal_diff).verdict == Verdict.MERGE

    def test_replaced_test_disclosure_evolution_fluff_and_pure_deletion(self) -> None:
        """Protocol evolution passes; vague fluff on multi-test diff & pure deletion with '无' fail."""
        engine = AdjudicationEngine()
        single_diff = (
            "diff --git a/tests/test_proto.py b/tests/test_proto.py\n"
            "--- a/tests/test_proto.py\n"
            "+++ b/tests/test_proto.py\n"
            "@@ -1,3 +1,3 @@\n"
            "-def test_legacy_protocol():\n"
            "-    assert out['mode'] == 'legacy'\n"
            "+def test_v2_protocol():\n"
            "+    assert out['mode'] == 'strict'\n"
        )
        evolution_spec = (
            "## 3. 测试与验证说明\n\n"
            "- **变更测试断言说明**：原 test_legacy_protocol 耦合旧版弱契约已废弃，"
            "按新版协议规范已对齐真实业务语义并更新为 test_v2_protocol。\n"
        )
        assert engine.adjudicate(evolution_spec, single_diff).verdict == Verdict.MERGE

        multi_diff = (
            "diff --git a/tests/test_multi.py b/tests/test_multi.py\n"
            "--- a/tests/test_multi.py\n"
            "+++ b/tests/test_multi.py\n"
            "@@ -1,6 +1,6 @@\n"
            " def test_alpha():\n"
            "-    assert calc(1) == 10\n"
            "+    assert calc(1) == 99\n"
            " def test_beta():\n"
            "-    assert calc(2) == 20\n"
            "+    assert calc(2) == 88\n"
        )
        vague_spec = (
            "## 3. 测试与验证说明\n\n"
            "- **变更测试断言说明**：原断言不合理，已对齐业务语义。\n"
        )
        assert (
            engine.adjudicate(vague_spec, multi_diff).verdict == Verdict.REJECT_REFACTOR
        )

        pure_delete_diff = (
            "diff --git a/tests/test_obsolete.py b/tests/test_obsolete.py\n"
            "--- a/tests/test_obsolete.py\n"
            "+++ b/tests/test_obsolete.py\n"
            "@@ -1,3 +0,0 @@\n"
            "-def test_obsolete_case():\n"
            "-    assert run() == 1\n"
        )
        none_spec = "## 3. 测试与验证说明\n\n- **变更测试断言说明**：无\n"
        assert engine.adjudicate(none_spec, pure_delete_diff).verdict == Verdict.HOLD

    def test_fenced_commands_table_cells_empty_pr_siblings_and_task_goal_stop(
        self,
    ) -> None:
        """Indented fences, <string>/\\\\| cells, empty PR siblings, and heading-stopped goal work."""
        pr_with_fence = (
            "## 摘要\n\n"
            "## 1. 架构变更与清理\n\n"
            "- **根因修改位置**：`harness/config/loader.py`\n"
            "- **同级场景覆盖**：   \n"
            "- **已移除旧路径**：无\n\n"
            "## 3. 测试与验证说明\n\n"
            "- **最小验证命令**：\n"
            "  ```bash\n"
            "  # check pipe | comment inside fence\n"
            "  pytest tests/unit/test_config.py -q\n"
            "  ```\n"
            "- **变更测试断言说明**：无\n"
        )
        found_cmd, cmd_val = extract_contract_field(pr_with_fence, "最小验证命令")
        assert found_cmd is True
        assert "pytest tests/unit/test_config.py -q" in cmd_val
        assert "# check pipe | comment inside fence" in cmd_val
        stripped_pr = strip_contract_field(pr_with_fence, "最小验证命令")
        assert "pytest tests/unit/test_config.py -q" not in stripped_pr

        baseline_empty = BaselineModeler().model_baseline(pr_with_fence)
        assert baseline_empty.task_goal == "未命名任务"
        assert "同级场景覆盖为空" in baseline_empty.contract_defects

        diff_ok = (
            "diff --git a/harness/config/loader.py b/harness/config/loader.py\n"
            "--- a/harness/config/loader.py\n"
            "+++ b/harness/config/loader.py\n"
            "@@ -1,2 +1,3 @@\n"
            "+# fix\n"
        )
        assert (
            AdjudicationEngine().adjudicate(pr_with_fence, diff_ok).verdict
            == Verdict.REJECT_REFACTOR
        )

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

    def test_formatter_multi_file_diff_does_not_misattribute_fourth_file(self) -> None:
        """Blocking item for the 4th file must not attribute locations to the first 3 files."""
        multi_diff = (
            "diff --git a/a.py b/a.py\n+x = 1\n"
            "diff --git a/b.py b/b.py\n+y = 2\n"
            "diff --git a/c.py b/c.py\n+z = 3\n"
            "diff --git a/d_ui/view.py b/d_ui/view.py\n+w = 4\n"
        )
        blades = [
            BladeResult(
                blade=BladeType.ROOT_CAUSE,
                passed=False,
                score=0.0,
                observations=("违规修改集中在 `d_ui/view.py`",),
                fatal_cause="[P0] 表现层兜底 `d_ui/view.py`",
                remediation="回到源头",
            ),
            BladeResult(
                blade=BladeType.COMPLEXITY_ROI,
                passed=False,
                score=0.2,
                observations=("未指定路径的通用复杂度超标",),
                fatal_cause="复杂度超标 (P0 阻断)",
                remediation="简化实现",
            ),
        ]
        report = InvertedPyramidFormatter().format(
            task_spec="多文件重构",
            pr_diff=multi_diff,
            baseline=None,
            blade_evaluations=blades,
            verdict=Verdict.REJECT_REFACTOR,
            fatal_cause="存在阻断项",
        )
        assert "- **代码位置**：`d_ui/view.py`" in report
        assert "- **代码位置**：待整改模块核心变更点" in report
        assert "`a.py`" not in report and "`b.py`" not in report and "`c.py`" not in report


class TestRound2AdjudicationContracts:
    """Tests for segment globs, symbol scopes, literal stripping, and assertion audit."""

    @pytest.mark.parametrize(
        ("title", "expected"),
        [
            ("fix(cli): CLI 检查入口统一复用默认规则集", True),
            ("fix(rules): `TestRule` 放行星号解包断言", True),
            ("refactor(ast): `AST` 解析缓存统一归一", True),
            ("fix(cli): English only summary", False),
            ("fix(cli):    ", False),
            ("fix(cli): \n换行标题", False),
            ("fix(rules): `TestContractRule` 放行星号解包断言", False),
        ],
    )
    def test_pr_title_allows_leading_english_terms_and_backticks(
        self, title: str, expected: bool
    ) -> None:
        assert validate_pr_title(title) is expected

    def test_segment_glob_and_dotted_symbol_scopes(self) -> None:
        assert path_matches_scope("harness/cli/entrypoint.py", "harness/*.py") is False
        assert path_matches_scope("harness/top.py", "harness/*.py") is True
        assert path_matches_scope("harness/top.py", "harness/**/*.py") is True
        assert path_matches_scope("harness/cli/entrypoint.py", "harness/**/*.py") is True
        assert path_matches_scope("harness/cli/entrypoint.py", "harness/*") is False
        assert path_matches_scope("harness/top.py", "harness/*") is True
        assert path_matches_scope("harness/mod1.py", "harness/mod?.py") is True
        assert path_matches_scope("harness/mod12.py", "harness/mod?.py") is False

        extracted = extract_scope_paths(
            ["harness.rules.engine.RuleEngine", "harness/config/loader.py::load_config#L10"]
        )
        assert extracted == ["harness/rules/engine/RuleEngine", "harness/config/loader.py"]
        assert path_matches_scope("harness/rules/engine.py", extracted[0]) is True
        assert path_matches_scope("harness/rules/cleanliness_rule.py", extracted[0]) is False
        assert path_matches_scope("harness/rules/engine.py", "harness/rules/engine/") is False
        assert path_matches_scope("harness/rules/__init__.py", "harness.rules.RuleEngine") is True
        assert path_matches_scope("harness/rules/engine.py", "harness/rules/engine/A/B/C") is False

    def test_prose_target_layer_falls_back_to_root_module_scope(self) -> None:
        issue = (
            "## 摘要\n\n修复加载异常。\n\n"
            "- **归属模块**：`harness/config/loader.py`\n\n"
            "## 2. 架构归属与影响范围\n\n"
            "- **目标公共层**：配置解析核心层\n"
            "- **同级影响范围**：YAML、JSON\n"
            "- **待移除旧路径**：无\n"
        )
        baseline = BaselineModeler().model_baseline(issue)
        assert baseline.expected_layer == "配置解析核心层"
        assert baseline.allowed_scopes == ("harness/config/loader.py",)

        engine = AdjudicationEngine()
        in_scope = "diff --git a/harness/config/loader.py b/harness/config/loader.py\n+x = 1\n"
        out_scope = "diff --git a/harness/cli/entrypoint.py b/harness/cli/entrypoint.py\n+x = 1\n"
        assert engine.adjudicate(issue, in_scope).verdict == Verdict.MERGE
        assert engine.adjudicate(issue, out_scope).verdict == Verdict.REJECT_REFACTOR

    @pytest.mark.parametrize(
        "unicode_header",
        [
            "diff --git a/src/配置.py b/src/配置.py",
            'diff --git "a/src/\\351\\205\\215\\347\\275\\256.py" "b/src/\\351\\205\\215\\347\\275\\256.py"',
        ],
    )
    def test_formatter_unicode_multi_file_location_extraction(
        self, unicode_header: str
    ) -> None:
        multi_diff = f"diff --git a/a.py b/a.py\n+x = 1\n{unicode_header}\n+y = 2\n"
        blades = [
            BladeResult(
                blade=BladeType.ROOT_CAUSE,
                passed=False,
                score=0.0,
                observations=("修改了未对齐范围的文件: `src/配置.py`",),
                fatal_cause="[P0] 修改超出已对齐的作用域范围: src/配置.py",
                remediation="收敛改动",
            )
        ]
        report = InvertedPyramidFormatter().format(
            task_spec="多文件变更",
            pr_diff=multi_diff,
            baseline=None,
            blade_evaluations=blades,
            verdict=Verdict.REJECT_REFACTOR,
            fatal_cause="存在阻断项",
        )
        assert "- **代码位置**：`src/配置.py`" in report
        assert "待整改模块核心变更点" not in report

    def test_self_hosting_rule_literals_and_docs_return_merge(self) -> None:
        pr_spec = (
            "## 摘要\n\n完善规则与文档。\n\n"
            "## 1. 架构变更与清理\n\n"
            "- **根因修改位置**：`harness/rules/sample_guard.py`, `tests/unit/test_fixtures.py`\n"
            "- **同级场景覆盖**：规则引擎、夹具字符串、文档说明\n"
            "- **已移除旧路径**：无\n- **未覆盖项与保留分支**：无\n\n"
            "## 3. 测试与验证说明\n\n- **变更测试断言说明**：无\n"
        )
        self_diff = (
            "diff --git a/docs/guide.md b/docs/guide.md\n"
            "+严禁写入 `if use_legacy:`、`sample_id == 'sample_xyz'`、`# unaligned change` 与 `assert True`\n"
            "diff --git a/harness/rules/sample_guard.py b/harness/rules/sample_guard.py\n"
            "+PAT_LEGACY = r\"if\\s+use_(?:legacy|v2)\"\n"
            "+PAT_ASSERT = \"assert True\"\n"
            "+PAT_SCOPE = \"# unaligned change\"\n"
            "+PAT_POISON = \"# 保护错误特判的毒药测试\"\n"
            "+DOC = \"\"\"\n"
            "+if sample_id == 'sample_xyz':\n"
            "+    assert True\n"
            "+'state_1': {}\n"
            "+def test_fake():\n"
            "+    assert True\n"
            "+\"\"\"\n"
            "diff --git a/tests/unit/test_fixtures.py b/tests/unit/test_fixtures.py\n"
            "+def test_rule_strings():\n"
            "+    sample = \"def test_fake():\\n    assert True\"\n"
            "+    assert PAT_ASSERT != sample\n"
        )
        report = AdjudicationEngine().adjudicate(pr_spec, self_diff)
        assert report.verdict == Verdict.MERGE

    def test_prod_internal_assert_deletion_returns_merge(self) -> None:
        pr_spec = (
            "## 摘要\n\n移除内部断言改为显式分支。\n\n"
            "## 1. 架构变更与清理\n\n"
            "- **根因修改位置**：`harness/config/loader.py`\n"
            "- **同级场景覆盖**：YAML、JSON\n"
            "- **已移除旧路径**：无\n- **未覆盖项与保留分支**：无\n\n"
            "## 3. 测试与验证说明\n\n- **变更测试断言说明**：无\n"
        )
        prod_diff = (
            "diff --git a/harness/config/loader.py b/harness/config/loader.py\n"
            "--- a/harness/config/loader.py\n+++ b/harness/config/loader.py\n"
            "@@ -10,3 +10,4 @@\n"
            "-    assert raw is not None\n"
            "+    if raw is None:\n+        return {}\n"
        )
        assert analyze_test_diff(split_diff_blocks(prod_diff)).modified_tests == frozenset()
        assert AdjudicationEngine().adjudicate(pr_spec, prod_diff).verdict == Verdict.MERGE

    def test_nested_helper_preserves_test_scope_and_blocks_cross_test_offset(self) -> None:
        diff = (
            "diff --git a/tests/unit/test_nested.py b/tests/unit/test_nested.py\n"
            "--- a/tests/unit/test_nested.py\n+++ b/tests/unit/test_nested.py\n"
            "@@ -1,6 +1,9 @@\n"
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
            "@@ -1,4 +1,5 @@\n"
            " def test_a():\n"
            "-    assert helper() == 1  # old\n"
            "+    if True:\n"
            "+        assert helper() == 1  # reformatted\n"
        )
        assert AdjudicationEngine().adjudicate(none_spec, identical_move_diff).verdict == Verdict.MERGE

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

    def test_strict_disclosure_target_binding_blocks_bypass_and_allows_batch(self) -> None:
        engine = AdjudicationEngine()
        two_test_diff = (
            "diff --git a/tests/unit/test_pair.py b/tests/unit/test_pair.py\n"
            "--- a/tests/unit/test_pair.py\n+++ b/tests/unit/test_pair.py\n"
            "@@ -1,6 +1,6 @@\n"
            " def test_a():\n"
            "-    assert calc(1) == 10\n+    assert calc(1) == 20\n"
            " def test_b():\n"
            "-    assert calc(2) == 30\n+    assert calc(2) == 40\n"
        )
        vague_arrow = "- **变更测试断言说明**：原断言不合理：旧 -> 新，已对齐真实业务语义"
        unrelated_arrow = "- **变更测试断言说明**：原 test_unrelated 断言不合理 -> 现 test_other 已对齐真实业务语义"
        partial_spec = "- **变更测试断言说明**：原 test_a 断言不合理，已对齐真实业务语义"
        complete_spec = "- **变更测试断言说明**：原 test_a 与 test_b 断言耦合旧阈值不合理，已对齐真实业务语义"

        assert engine.adjudicate(vague_arrow, two_test_diff).verdict == Verdict.REJECT_REFACTOR
        assert engine.adjudicate(unrelated_arrow, two_test_diff).verdict == Verdict.REJECT_REFACTOR
        assert engine.adjudicate(partial_spec, two_test_diff).verdict == Verdict.REJECT_REFACTOR
        assert engine.adjudicate(complete_spec, two_test_diff).verdict == Verdict.MERGE

        batch_diff = (
            "diff --git a/tests/unit/test_batch.py b/tests/unit/test_batch.py\n"
            "--- a/tests/unit/test_batch.py\n+++ b/tests/unit/test_batch.py\n"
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

        helper_diff = (
            "diff --git a/tests/unit/test_helper_scope.py b/tests/unit/test_helper_scope.py\n"
            "--- a/tests/unit/test_helper_scope.py\n+++ b/tests/unit/test_helper_scope.py\n"
            "@@ -1,3 +1,3 @@\n"
            " def check_helper(v):\n-    assert v == 1\n+    assert v == 2\n"
        )
        helper_missing = "- **变更测试断言说明**：原断言不合理，已对齐真实业务语义"
        helper_ok = "- **变更测试断言说明**：test_helper_scope 内辅助断言原耦合旧返回码不合理，已对齐真实业务语义"
        assert engine.adjudicate(helper_missing, helper_diff).verdict == Verdict.REJECT_REFACTOR
        assert engine.adjudicate(helper_ok, helper_diff).verdict == Verdict.MERGE

    def test_comment_mentioning_tautology_is_ignored_while_real_tautology_fails(self) -> None:
        engine = AdjudicationEngine()
        spec = "## 3. 测试与验证说明\n\n- **变更测试断言说明**：无\n"
        comment_diff = (
            "diff --git a/tests/unit/test_doc_note.py b/tests/unit/test_doc_note.py\n"
            "--- a/tests/unit/test_doc_note.py\n+++ b/tests/unit/test_doc_note.py\n"
            "@@ -1,2 +1,4 @@\n"
            " def test_note():\n"
            "+    # Never write assert True or assert 1 == 1 in suites\n"
            "+    assert compute(2) == 4\n"
        )
        assert engine.adjudicate(spec, comment_diff).verdict == Verdict.MERGE

    def test_class_qualified_assertions_and_raises_checks_require_disclosure(self) -> None:
        engine = AdjudicationEngine()
        none_spec = "## 3. 测试与验证说明\n\n- **变更测试断言说明**：无\n"
        cross_class_diff = (
            "diff --git a/tests/unit/test_classes.py b/tests/unit/test_classes.py\n"
            "--- a/tests/unit/test_classes.py\n+++ b/tests/unit/test_classes.py\n"
            "@@ -1,8 +1,8 @@\n"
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
            "@@ -1,4 +1,3 @@\n"
            " def test_invalid_input():\n"
            "-    with pytest.raises(ValueError):\n"
            "-        parse_item('')\n"
            "+    parse_item('')\n"
        )
        assert engine.adjudicate(none_spec, removed_raises_diff).verdict == Verdict.HOLD

        weakened_raises_diff = (
            "diff --git a/tests/unit/test_exc.py b/tests/unit/test_exc.py\n"
            "--- a/tests/unit/test_exc.py\n+++ b/tests/unit/test_exc.py\n"
            "@@ -1,3 +1,3 @@\n"
            " def test_invalid_input():\n"
            "-    with pytest.raises(ValueError):\n"
            "+    with pytest.raises(Exception):\n"
            "         parse_item('')\n"
        )
        assert engine.adjudicate(none_spec, weakened_raises_diff).verdict == Verdict.REJECT_REFACTOR

        preserved_raises_diff = (
            "diff --git a/tests/unit/test_exc.py b/tests/unit/test_exc.py\n"
            "--- a/tests/unit/test_exc.py\n+++ b/tests/unit/test_exc.py\n"
            "@@ -1,4 +1,5 @@\n"
            " def test_invalid_input():\n"
            "-    with pytest.raises( ValueError ):\n"
            "-        parse_item('')\n"
            "+    for bad in ('', ' '):\n"
            "+        with pytest.raises(ValueError):\n"
            "+            parse_item(bad)\n"
        )
        assert engine.adjudicate(none_spec, preserved_raises_diff).verdict == Verdict.MERGE

    def test_formatter_prefers_exact_diff_path_over_glued_chinese_prefix(self) -> None:
        multi_diff = (
            'diff --git "a/src/\\351\\205\\215\\347\\275\\256.py" "b/src/\\351\\205\\215\\347\\275\\256.py"\n'
            "@@ -1 +1 @@\n-a = 1\n+a = 2\n"
            "diff --git a/src/other.py b/src/other.py\n"
            "@@ -1 +1 @@\n-b = 1\n+b = 2\n"
        )
        blade = BladeResult(
            blade=BladeType.ROOT_CAUSE,
            passed=False,
            score=0.0,
            observations=("需要修改src/配置.py。",),
            fatal_cause="源头未闭环 (P0 阻断)",
            remediation="在 src/配置.py 修正默认项",
        )
        report = InvertedPyramidFormatter().format(
            "task", multi_diff, None, [blade], Verdict.REJECT_REFACTOR, "源头未闭环"
        )
        assert "- **代码位置**：`src/配置.py`" in report
        assert "`需要修改src/配置.py`" not in report


"""Unit tests covering L4 unanchored adjudication, surgical blades, diff inspector, and formatter."""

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
    validate_issue_title,
    validate_pr_title,
)
from harness.adjudication.contract_validator import validate_review_contract
from harness.adjudication.diff_inspector import (
    analyze_test_diff,
    extract_deleted_files,
    extract_deleted_python_symbols,
    split_diff_blocks,
)
from harness.adjudication.formatter import InvertedPyramidFormatter
from harness.adjudication.surgical_blades import (
    BladeResult,
    BladeType,
    SurgicalBladesEvaluator,
)
from harness.config.schema import ReviewConfig
from harness.foundation.exceptions import AdjudicationError
from harness.foundation.types import ReviewContext, Verdict


def _blade_by_type(results: list[BladeResult], blade: BladeType) -> BladeResult:
    """Return the BladeResult matching blade from evaluator.evaluate output."""
    for res in results:
        if res.blade == blade:
            return res
    raise AssertionError(f"Missing blade result: {blade}")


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
        baseline = BaselineModeler().model_baseline(task_spec)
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
        baseline = BaselineModeler().model_baseline(task_spec)
        assert "同级影响范围为空" in baseline.contract_defects

    def test_model_baseline_stop_loss_missing_counterexample(self) -> None:
        task_spec = "# 熔断停手汇报\n\n尝试受阻，现熔断停手。"
        baseline = BaselineModeler().model_baseline(task_spec)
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
        baseline = BaselineModeler().model_baseline(task_spec)
        assert "PR 未覆盖项与保留分支说明存在逃避或未闭环描述" in baseline.contract_defects


class TestDiffInspectorAndSurgicalBlades:
    """Test diff extraction and deterministic surgical blade checks."""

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

    def test_extract_deleted_files_and_python_symbols(self) -> None:
        diff = (
            "diff --git a/pkg/dead.py b/pkg/dead.py\n"
            "deleted file mode 100644\n"
            "--- a/pkg/dead.py\n"
            "+++ /dev/null\n"
            "@@ -1,2 +0,0 @@\n"
            "-def old_mod_fn():\n"
            "-    return 1\n"
            "diff --git a/pkg/live.py b/pkg/live.py\n"
            "--- a/pkg/live.py\n"
            "+++ b/pkg/live.py\n"
            "@@ -1,7 +1,2 @@\n"
            "-def removed_fn():\n"
            "-    return 2\n"
            "-class OldConn:\n"
            "-    def close(self):\n"
            "-        return None\n"
            "-def kept_fn():\n"
            "+def kept_fn():\n"
            "     return 3\n"
        )
        blocks = split_diff_blocks(diff)
        assert extract_deleted_files(blocks) == ("pkg/dead.py",)
        assert extract_deleted_python_symbols(blocks) == (
            ("pkg/dead.py", "old_mod_fn"),
            ("pkg/live.py", "removed_fn"),
            ("pkg/live.py", "OldConn"),
        )

    def test_blade1_scope_compliance_and_clean_pass(self) -> None:
        evaluator = SurgicalBladesEvaluator(ReviewConfig(active_blades=(BladeType.ROOT_CAUSE,)))
        scoped_baseline = CounterfactualBaseline(
            task_goal="修复配置加载",
            problem_type="general",
            expected_layer="config",
            ideal_approach="源头修复",
            forbidden_shortcuts=(),
            sibling_scenarios=("YAML", "JSON"),
            expected_removals=(),
            allowed_scopes=("harness/config/loader.py",),
            min_test_requirements=(),
        )
        clean_diff = (
            "diff --git a/harness/config/loader.py b/harness/config/loader.py\n"
            "--- a/harness/config/loader.py\n"
            "+++ b/harness/config/loader.py\n"
            "@@ -10,2 +10,3 @@\n"
            "+    if not content: return default\n"
        )
        out_of_scope_diff = (
            "diff --git a/ui/renderer.py b/ui/renderer.py\n"
            "--- a/ui/renderer.py\n"
            "+++ b/ui/renderer.py\n"
            "@@ -1,2 +1,3 @@\n"
            "+    val = 'fallback'\n"
        )
        assert evaluator.evaluate("修复解析", clean_diff, scoped_baseline)[0].passed is True
        bad = evaluator.evaluate("修复解析", out_of_scope_diff, scoped_baseline)[0]
        assert bad.passed is False
        assert "ui/renderer.py" in (bad.fatal_cause or "")

    def test_blade3_evolution_pure_deletion_passes(
        self, baseline: CounterfactualBaseline
    ) -> None:
        evaluator = SurgicalBladesEvaluator(
            ReviewConfig(active_blades=(BladeType.EVOLUTION_THOROUGHNESS,))
        )
        diff = (
            "diff --git a/legacy.py b/legacy.py\n"
            "--- a/legacy.py\n"
            "+++ /dev/null\n"
            "@@ -1,1 +0,0 @@\n"
            "-def old_func(): return 1\n"
        )
        res = evaluator.evaluate("彻底清退废弃模块", diff, baseline)[0]
        assert res.passed is True
        assert res.score == 1.0

    def test_blade5_tautological_and_tampered_assertion_fail(
        self, baseline: CounterfactualBaseline
    ) -> None:
        evaluator = SurgicalBladesEvaluator(
            ReviewConfig(active_blades=(BladeType.INDEPENDENT_VERIFICATION,))
        )
        tautology_diff = (
            "diff --git a/tests/test_x.py b/tests/test_x.py\n"
            "--- a/tests/test_x.py\n"
            "+++ b/tests/test_x.py\n"
            "@@ -1,2 +1,4 @@\n"
            "+def test_tautology():\n"
            "+    assert True\n"
        )
        res_tau = evaluator.evaluate("测试验证", tautology_diff, baseline)[0]
        assert res_tau.passed is False
        assert "永真恒等式" in (res_tau.fatal_cause or "")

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
        dishonest_spec = "## 3. 测试与验证说明\n\n- **变更测试断言说明**：无\n"
        res_dishonest = evaluator.evaluate(dishonest_spec, replaced_diff, baseline)[0]
        assert res_dishonest.passed is False

        valid_spec = (
            "## 3. 测试与验证说明\n\n"
            "- **变更测试断言说明**：原 test_old_fake_protocol -> 现 test_real_host_protocol："
            "原断言为何不合理：原测试属于保护自造假协议的毒药测试；现新断言已对齐真实业务语义。\n"
        )
        res_valid = evaluator.evaluate(valid_spec, replaced_diff, baseline)[0]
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
                fatal_cause="[P0] 在消费端打补丁掩盖缺陷",
                remediation="回到数据源头根治",
            ),
            BladeResult(blade=BladeType.ABSTRACTION_GRANULARITY, passed=True, score=1.0),
            BladeResult(blade=BladeType.EVOLUTION_THOROUGHNESS, passed=True, score=1.0),
            BladeResult(blade=BladeType.COMPLEXITY_ROI, passed=True, score=1.0),
            BladeResult(blade=BladeType.INDEPENDENT_VERIFICATION, passed=True, score=1.0),
        ]
        report = formatter.format(
            task_spec="任务",
            pr_diff="diff --git a/ui/view.py b/ui/view.py\n+x = 1\n",
            baseline=None,
            blade_evaluations=blades,
            verdict=Verdict.REJECT_REFACTOR,
            fatal_cause="[P0] 在消费端打补丁掩盖缺陷",
        )
        lines = [line.strip() for line in report.strip().splitlines() if line.strip()]
        assert len(lines) >= 5
        assert lines[0] == "# PR 审查报告"
        assert lines[1] == "- **审查对象**：本地变更"
        assert lines[2] == "- **评审结论**：`驳回重构`"
        assert lines[3] == "- **核心结论**：[P0] 在消费端打补丁掩盖缺陷"
        assert lines[4] == "## 1. 架构与路线评审"
        assert "- **核心整改方向**：" not in report
        assert "| 评审维度 | 当前方案缺陷 | 建议重构方案 |" in report
        assert "- **宏观驳回证据**：" in report
        assert "- **更简等价方案草图**：" in report
        assert "- **原方案代价对比**：Downstream fix" in report
        assert "- **涉及路径**：`ui/view.py`" in report
        assert "## 2. 阻断问题清单" not in report
        assert "## 3. 复审验收标准" not in report
        assert "## 2. 复审验收标准" in report
        assert "待整改模块核心变更点" not in report
        assert "复现对比" not in report
        assert "测试缺口" not in report
        assert "- [ ] **" in report
        review_res = validate_review_contract(report)
        assert review_res.valid is True and review_res.issues == ()

    def test_formatter_comment_and_merge_p2_suggestions(self) -> None:
        formatter = InvertedPyramidFormatter()
        pass_blades = [BladeResult(blade=BladeType.ROOT_CAUSE, passed=True, score=1.0)]

        merge_no_p2 = formatter.format(
            task_spec="任务", pr_diff="diff --git a/a.py b/a.py\n+x=1\n",
            baseline=None, blade_evaluations=pass_blades,
            verdict=Verdict.MERGE, fatal_cause="全部通过",
        )
        assert "## 附：非阻断建议（P2）" not in merge_no_p2
        assert validate_review_contract(merge_no_p2).valid is True

        merge_with_p2 = formatter.format(
            task_spec="任务", pr_diff="diff --git a/a.py b/a.py\n+x=1\n",
            baseline=None, blade_evaluations=pass_blades,
            verdict=Verdict.MERGE, fatal_cause="全部通过",
            p2_suggestions=("`harness/a.py#L10`：可抽离重复常量",),
        )
        assert "## 附：非阻断建议（P2）" in merge_with_p2
        assert "`harness/a.py#L10`：可抽离重复常量" in merge_with_p2
        assert "file:///" not in merge_with_p2
        assert validate_review_contract(merge_with_p2).valid is True

        comment_rep = formatter.format(
            task_spec="任务", pr_diff="diff --git a/a.py b/a.py\n+x=1\n",
            baseline=None, blade_evaluations=pass_blades,
            verdict=Verdict.COMMENT, fatal_cause="Draft 预审通过",
            p2_suggestions=("`harness/a.py#L10`：可抽离重复常量",),
        )
        assert "- **评审结论**：`早期意见`" in comment_rep
        assert "## 1. 架构与路线评审" in comment_rep
        assert "## 附：非阻断建议（P2）" in comment_rep
        assert "## 2. 阻断问题清单" not in comment_rep
        assert "## 3. 复审验收标准" not in comment_rep
        assert validate_review_contract(comment_rep).valid is True

    def test_formatter_pr_id_line_numbers_hold_p0_p1_ordering_and_p2(self) -> None:
        formatter = InvertedPyramidFormatter()
        diff = "diff --git a/pkg/api.py b/pkg/api.py\n+x = 1\n"
        for raw_id, exp_h1, exp_target in (
            ("42", "# PR #42 审查报告", "- **审查对象**：PR #42"),
            ("#42", "# PR #42 审查报告", "- **审查对象**：PR #42"),
            ("PR #42", "# PR #42 审查报告", "- **审查对象**：PR #42"),
            ("PR #42 (head `abc`, base `main`)", "# PR #42 审查报告", "- **审查对象**：PR #42 (head `abc`, base `main`)"),
            ("", "# PR 审查报告", "- **审查对象**：本地变更"),
            ("feat/auth", "# PR 审查报告", "- **审查对象**：feat/auth"),
        ):
            rep = formatter.format("任务", diff, None, [], Verdict.MERGE, "通过", review_target=raw_id)
            lines = [ln.strip() for ln in rep.splitlines() if ln.strip()]
            assert lines[0] == exp_h1 and lines[1] == exp_target
            assert "| 评审维度 |" not in rep

        # HOLD sorts P0 before P1, preserves :line -> #Lline & #L10-L30, and renders trailing P2
        mixed_blades = [
            BladeResult(BladeType.INDEPENDENT_VERIFICATION, False, 0.5, ("见 `pkg/api.py#L10-L30`",), "[P1] 缺边界测", "补测试", "P1"),
            BladeResult(BladeType.ROOT_CAUSE, False, 0.0, ("`pkg/api.py:42` [fail_fast] 静默吞错",), "[P0] 静默吞异常", "移除吞错", "P0"),
            BladeResult(BladeType.EVOLUTION_THOROUGHNESS, False, 0.0, ("pkg/caller.py:9 残留引用",), "[P0] 残留旧引用", "迁移调用方", "P0"),
        ]
        hold_rep = formatter.format(
            "任务", diff, None, mixed_blades, Verdict.HOLD, "[P0] 静默吞异常",
            p2_suggestions=("`pkg/api.py#L8`：可提取常量",), review_target="#42",
        )
        assert hold_rep.splitlines()[0] == "# PR #42 审查报告"
        assert "- **宏观驳回证据**：" not in hold_rep
        assert hold_rep.index("### [P0-1]") < hold_rep.index("### [P0-2]") < hold_rep.index("### [P1-1]")
        assert "- **代码位置**：`pkg/api.py#L42`" in hold_rep
        assert "- **代码位置**：`pkg/caller.py#L9`" in hold_rep
        assert "- **代码位置**：`pkg/api.py#L10-L30`" in hold_rep
        assert hold_rep.index("## 3. 复审验收标准") < hold_rep.index("## 附：非阻断建议（P2）")
        assert validate_review_contract(hold_rep).valid is True

        # REJECT_REFACTOR with empty blades still emits 3-column table + macro evidence, never P2
        rej_rep = formatter.format(
            "任务", diff, None, [], Verdict.REJECT_REFACTOR, "架构层级错",
            p2_suggestions=("忽略该 P2",),
        )
        assert "| **维度一：根因定位** |" in rej_rep and "- **宏观驳回证据**：" in rej_rep
        assert "## 附：非阻断建议（P2）" not in rej_rep
        assert validate_review_contract(rej_rep).valid is True

        # Engine passthrough of ReviewContext.pr_id to formatter H1/target
        ctx = ReviewContext(pr_id="#99", task_spec="修复", pr_diff=diff)
        eng_rep = AdjudicationEngine().adjudicate("修复", diff, context=ctx)
        assert eng_rep.markdown_output.startswith("# PR #99 审查报告\n- **审查对象**：PR #99\n")
        assert validate_review_contract(eng_rep.markdown_output).valid is True


class TestAdjudicationEngine:
    """Test AdjudicationEngine integration, verdict deduction, and contract rules."""

    def test_adjudicate_empty_diff_and_task_raise(self) -> None:
        engine = AdjudicationEngine()
        with pytest.raises(AdjudicationError):
            engine.adjudicate("任务", "")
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
        assert found is True and items == []

        diff = (
            "diff --git a/harness/config/loader.py b/harness/config/loader.py\n"
            "+def load_clean(): return HarnessConfig()\n"
            "diff --git a/tests/unit/test_loader.py b/tests/unit/test_loader.py\n"
            "+def test_empty_yaml_and_json():\n"
            "+    assert load_clean() == HarnessConfig()\n"
        )
        assert AdjudicationEngine().adjudicate(pr_spec, diff).verdict == Verdict.MERGE

    def test_issue_template_with_html_comments_and_expected_removals(self) -> None:
        issue_spec = (
            "## 摘要\n"
            "<!-- 用一两句话说明现象与根因 -->\n"
            "配置解析源头统一处理空文件输入。\n\n"
            "- **问题类别**：`公共逻辑缺陷`\n"
            "- **归属模块**：`harness/config/loader.py`\n\n"
            "## 2. 架构归属与影响范围\n"
            "- **目标公共层**：`harness/config/loader.py`\n"
            "- **同级影响范围**：空 YAML、空 JSON\n"
            "- **待移除旧路径**：无\n"
        )
        diff = "diff --git a/harness/config/loader.py b/harness/config/loader.py\n+def load_clean(): return HarnessConfig()\n"
        engine = AdjudicationEngine()
        assert engine.adjudicate(issue_spec, diff).verdict == Verdict.MERGE

        issue_requiring_removal = issue_spec.replace(
            "- **待移除旧路径**：无",
            "- **待移除旧路径**：`legacy_yaml_fallback`",
        )
        assert engine.adjudicate(issue_requiring_removal, diff).verdict == Verdict.REJECT_REFACTOR

    def test_markdown_colon_inside_bold_and_inline_pipe_table_variants(self) -> None:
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
        assert found_scope is True and "harness/config/loader.py" in raw_scope
        found_sib, raw_sib = extract_contract_field(variant_doc, "同级影响范围")
        assert found_sib is True and "空 YAML" in raw_sib
        rows = extract_comparison_rows(variant_doc)
        assert len(rows) == 2 and "`a | b`" in rows[0][0] and rows[1][2] == "完整保留"

    def test_dotted_and_fallback_scopes_and_ast_boundary(self) -> None:
        dotted_issue = (
            "## 摘要\n\n修复配置加载。\n\n"
            "## 2. 架构归属与影响范围\n\n"
            "- **目标公共层**：`harness.config.loader`\n"
            "- **同级影响范围**：YAML、JSON\n"
            "- **待移除旧路径**：无\n"
        )
        assert BaselineModeler().model_baseline(dotted_issue).allowed_scopes == ("harness/config/loader",)
        diff_loader = "diff --git a/harness/config/loader.py b/harness/config/loader.py\n+# fix\n"
        diff_cli = "diff --git a/harness/cli/entrypoint.py b/harness/cli/entrypoint.py\n+# out of scope\n"
        engine = AdjudicationEngine()
        assert engine.adjudicate(dotted_issue, diff_loader).verdict == Verdict.MERGE
        assert engine.adjudicate(dotted_issue, diff_cli).verdict == Verdict.REJECT_REFACTOR

        ast_issue = dotted_issue.replace("harness.config.loader", "ast")
        diff_ast = "diff --git a/harness/ast/standard_parser.py b/harness/ast/standard_parser.py\n+# fix\n"
        diff_fast = "diff --git a/harness/cli/fast_runner.py b/harness/cli/fast_runner.py\n+# bad\n"
        assert engine.adjudicate(ast_issue, diff_ast).verdict == Verdict.MERGE
        bad_ast = engine.adjudicate(ast_issue, diff_fast)
        assert bad_ast.verdict == Verdict.REJECT_REFACTOR and "fast_runner.py" in bad_ast.fatal_cause

    def test_prod_scope_with_test_contract_rule_allows_accompanying_unit_test(self) -> None:
        issue = (
            "## 摘要\n\n加固测试契约规则。\n\n## 2. 架构归属与影响范围\n\n"
            "- **目标公共层**：`harness/rules/test_contract_rule.py`\n"
            "- **同级影响范围**：私有导入、恒真断言\n- **待移除旧路径**：无\n"
        )
        diff = (
            "diff --git a/harness/rules/test_contract_rule.py b/harness/rules/test_contract_rule.py\n+# harden\n"
            "diff --git a/tests/unit/test_test_contract_rule.py b/tests/unit/test_test_contract_rule.py\n"
            "+def test_hardened():\n+    assert check_rule() == []\n"
        )
        assert AdjudicationEngine().adjudicate(issue, diff).verdict == Verdict.MERGE

    def test_expected_removals_requires_actual_identifier_deletion(self) -> None:
        issue = (
            "## 摘要\n\n移除旧配置回退逻辑。\n\n## 2. 架构归属与影响范围\n\n"
            "- **目标公共层**：`harness/config/loader.py`\n"
            "- **同级影响范围**：YAML、JSON\n- **待移除旧路径**：`legacy_yaml_fallback`\n"
        )
        unrelated_diff = (
            "diff --git a/harness/config/loader.py b/harness/config/loader.py\n"
            "@@ -1,1 +1,1 @@\n-TIMEOUT = 30\n+TIMEOUT = 60\n"
        )
        real_removal_diff = (
            "diff --git a/harness/config/loader.py b/harness/config/loader.py\n"
            "@@ -1,2 +1,2 @@\n-def legacy_yaml_fallback():\n-    return None\n"
            "+def load_default():\n+    return HarnessConfig()\n"
        )
        engine = AdjudicationEngine()
        assert engine.adjudicate(issue, unrelated_diff).verdict == Verdict.REJECT_REFACTOR
        assert engine.adjudicate(issue, real_removal_diff).verdict == Verdict.MERGE

    def test_replaced_test_disclosure_and_strict_target_binding(self) -> None:
        engine = AdjudicationEngine()
        two_test_diff = (
            "diff --git a/tests/unit/test_pair.py b/tests/unit/test_pair.py\n"
            "@@ -1,4 +1,4 @@\n"
            " def test_a():\n-    assert calc(1) == 10\n+    assert calc(1) == 20\n"
            " def test_b():\n-    assert calc(2) == 30\n+    assert calc(2) == 40\n"
        )
        vague = "- **变更测试断言说明**：原断言不合理：旧 -> 新，已对齐真实业务语义"
        partial = "- **变更测试断言说明**：原 test_a 断言不合理，已对齐真实业务语义"
        complete = "- **变更测试断言说明**：原 test_a 与 test_b 断言耦合旧阈值不合理，已对齐真实业务语义"
        vague_rep = engine.adjudicate(vague, two_test_diff)
        partial_rep = engine.adjudicate(partial, two_test_diff)
        assert vague_rep.verdict == Verdict.HOLD and "### [P0-1]" in vague_rep.markdown_output
        assert partial_rep.verdict == Verdict.HOLD and "### [P0-1]" in partial_rep.markdown_output
        assert engine.adjudicate(complete, two_test_diff).verdict == Verdict.MERGE

        pure_delete_diff = (
            "diff --git a/tests/test_obsolete.py b/tests/test_obsolete.py\n"
            "@@ -1,2 +0,0 @@\n-def test_obsolete_case():\n-    assert run() == 1\n"
        )
        none_spec = "## 3. 测试与验证说明\n\n- **变更测试断言说明**：无\n"
        assert engine.adjudicate(none_spec, pure_delete_diff).verdict == Verdict.HOLD

    def test_fenced_commands_table_cells_and_multi_file_formatter(self) -> None:
        pr_with_fence = (
            "## 摘要\n\n## 1. 架构变更与清理\n\n"
            "- **根因修改位置**：`harness/config/loader.py`\n"
            "- **同级场景覆盖**：   \n"
            "- **已移除旧路径**：无\n\n"
            "## 3. 测试与验证说明\n\n"
            "- **最小验证命令**：\n  ```bash\n  pytest tests/unit/test_config.py -q\n  ```\n"
            "- **变更测试断言说明**：无\n"
        )
        found_cmd, cmd_val = extract_contract_field(pr_with_fence, "最小验证命令")
        assert found_cmd is True and "pytest tests/unit/test_config.py -q" in cmd_val
        assert "pytest tests/unit/test_config.py -q" not in strip_contract_field(pr_with_fence, "最小验证命令")

        baseline_empty = BaselineModeler().model_baseline(pr_with_fence)
        assert baseline_empty.task_goal == "未命名任务"
        assert "同级场景覆盖为空" in baseline_empty.contract_defects

        multi_diff = (
            "diff --git a/a.py b/a.py\n+x = 1\n"
            "diff --git a/b.py b/b.py\n+y = 2\n"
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
            verdict=Verdict.HOLD,
            fatal_cause="存在阻断项",
        )
        assert "- **代码位置**：`d_ui/view.py`" in report
        assert "待整改模块核心变更点" not in report
        assert "`a.py`" not in report and "`b.py`" not in report

        reject_report = InvertedPyramidFormatter().format(
            task_spec="多文件重构",
            pr_diff=multi_diff,
            baseline=None,
            blade_evaluations=blades,
            verdict=Verdict.REJECT_REFACTOR,
            fatal_cause="存在阻断项",
        )
        assert "- **涉及路径**：`d_ui/view.py`" in reject_report
        assert "## 2. 阻断问题清单" not in reject_report
        assert "待整改模块核心变更点" not in reject_report
        assert "`a.py`" not in reject_report and "`b.py`" not in reject_report

    @pytest.mark.parametrize(
        ("title", "expected"),
        [
            ("feat(cli): CLI 检查入口统一复用默认规则集", True),
            ("fix(rules): `TestRule` 放行星号解包断言", True),
            ("refactor(adjudication/contract_validator): " + "甲" * 35 + " (#123, 1/2)", True),
            ("perf(adjudication/contract_validator): " + "甲" * 36 + " (#123, 1/2)", False),
            ("docs(specs): 统一规范文档与样例包结构 (#45, 2/2)", True),
            ("test(adjudication): 补齐分阶段交付校验测试", True),
            ("chore(config): 调整门禁阈值配置", True),
            ("bug(cli): PR 不允许使用 bug 前缀", False),
            ("feat(cli): 分阶段序号越界非法 (#12, 3/2)", False),
            ("feat(cli): 分阶段序号为零非法 (#12, 0/2)", False),
            ("feat(cli): (#12, 1/2)", False),
            ("fix(cli): English only summary", False),
            ("fix(cli):    ", False),
            ("fix(cli): \n换行标题", False),
        ],
    )
    def test_pr_title_validation(self, title: str, expected: bool) -> None:
        assert validate_pr_title(title) is expected

    @pytest.mark.parametrize(
        ("title", "expected"),
        [
            ("bug(rules): 目录忽略匹配误用绝对路径导致扫描漏检", True),
            ("feat(cli): 新增契约校验命令", True),
            ("refactor(adjudication/contract_validator): " + "乙" * 35, True),
            ("refactor(adjudication/contract_validator): " + "乙" * 36, False),
            ("perf(ast): 优化符号索引缓存命中率", True),
            ("docs(specs): 精简常驻规范契约说明", True),
            ("test(rules): 补充路径坐标系边界回归测试", True),
            ("chore(repo): 更新仓库门禁配置", True),
            ("fix(cli): Issue 应使用 bug 而非 fix", False),
        ],
    )
    def test_issue_title_validation(self, title: str, expected: bool) -> None:
        assert validate_issue_title(title) is expected

    def test_staged_delivery_and_draft_comment_semantics(self) -> None:
        engine = AdjudicationEngine()
        diff = "diff --git a/harness/config/loader.py b/harness/config/loader.py\n+def ok(): return 1\n"

        staged_with_tracking = (
            "# refactor(config): 分阶段迁移配置加载 (#12, 1/2)\n\n"
            "## 摘要\n\n完成第一阶段配置加载。\n\n"
            "- **交付范围**：`分阶段交付 (1/2)`\n\n"
            "## 1. 架构变更与清理\n\n"
            "- **根因修改位置**：`harness/config/loader.py`\n"
            "- **同级场景覆盖**：YAML、JSON\n"
            "- **已移除旧路径**：无\n"
            "- **未覆盖项与保留分支**：暂未覆盖 TOML 入口，后续见 #43 退场。\n"
        )
        rep_ok = engine.adjudicate(staged_with_tracking, diff)
        assert rep_ok.verdict == Verdict.MERGE

        staged_no_tracking = staged_with_tracking.replace("后续见 #43 退场", "后续再补")
        no_track_rep = engine.adjudicate(staged_no_tracking, diff)
        assert no_track_rep.verdict == Verdict.HOLD and "### [P0-1]" in no_track_rep.markdown_output

        full_with_uncovered = staged_with_tracking.replace("`分阶段交付 (1/2)`", "`全量交付`")
        full_uncov_rep = engine.adjudicate(full_with_uncovered, diff)
        assert full_uncov_rep.verdict == Verdict.HOLD and "### [P0-1]" in full_uncov_rep.markdown_output

        draft_ctx = ReviewContext(pr_id="draft-1", task_spec=staged_with_tracking, pr_diff=diff, is_draft=True)
        draft_clean = engine.adjudicate(staged_with_tracking, diff, context=draft_ctx)
        assert draft_clean.verdict == Verdict.COMMENT
        assert "`早期意见`" in draft_clean.markdown_output
        assert "Draft 早期预审" in draft_clean.prompt_bundle_markdown

        # In-progress soft contract defect in Draft mode -> COMMENT (early hint)
        draft_soft = engine.adjudicate(staged_no_tracking, diff, context=draft_ctx)
        assert draft_soft.verdict == Verdict.COMMENT

        # Even macro P0 directional error in Draft mode -> COMMENT (non-blocking early feedback with ## 1 table)
        scoped_spec = (
            "## 摘要\n\n仅修改配置加载器。\n\n"
            "- **目标公共层**：`harness/config/loader.py`\n"
            "- **同级影响范围**：YAML、JSON\n"
            "- **待移除旧路径**：无\n"
        )
        wrong_dir_diff = "diff --git a/ui/renderer.py b/ui/renderer.py\n+x = 1\n"
        draft_hard_p0 = engine.adjudicate(scoped_spec, wrong_dir_diff, context=draft_ctx)
        assert draft_hard_p0.verdict == Verdict.COMMENT
        assert "ui/renderer.py" in draft_hard_p0.fatal_cause
        assert "| **维度一：根因定位** |" in draft_hard_p0.markdown_output
        assert "- **宏观驳回证据**：" not in draft_hard_p0.markdown_output
        assert "## 2. 阻断问题清单" not in draft_hard_p0.markdown_output
        assert validate_review_contract(draft_hard_p0.markdown_output).valid is True

    def test_segment_glob_and_self_hosting_literals(self) -> None:
        assert path_matches_scope("harness/cli/entrypoint.py", "harness/*.py") is False
        assert path_matches_scope("harness/cli/entrypoint.py", "harness/**/*.py") is True
        extracted = extract_scope_paths(["harness.rules.engine.RuleEngine"])
        assert path_matches_scope("harness/rules/engine.py", extracted[0]) is True

        pr_spec = (
            "## 摘要\n\n完善规则与文档。\n\n"
            "## 1. 架构变更与清理\n\n"
            "- **根因修改位置**：`harness/rules/sample_guard.py`, `tests/unit/test_fixtures.py`\n"
            "- **同级场景覆盖**：规则引擎、文档说明\n"
            "- **已移除旧路径**：无\n- **未覆盖项与保留分支**：无\n\n"
            "## 3. 测试与验证说明\n\n- **变更测试断言说明**：无\n"
        )
        self_diff = (
            "diff --git a/docs/guide.md b/docs/guide.md\n"
            "+严禁写入 `assert True`\n"
            "diff --git a/harness/rules/sample_guard.py b/harness/rules/sample_guard.py\n"
            "+PAT_ASSERT = \"assert True\"\n"
            "diff --git a/tests/unit/test_fixtures.py b/tests/unit/test_fixtures.py\n"
            "+def test_rule_strings():\n+    assert PAT_ASSERT == \"assert True\"\n"
        )
        assert AdjudicationEngine().adjudicate(pr_spec, self_diff).verdict == Verdict.MERGE

    def test_assertion_tampering_and_raises_checks(self) -> None:
        engine = AdjudicationEngine()
        none_spec = "## 3. 测试与验证说明\n\n- **变更测试断言说明**：无\n"
        weakened_raises_diff = (
            "diff --git a/tests/unit/test_exc.py b/tests/unit/test_exc.py\n"
            "@@ -1,4 +1,4 @@\n"
            " def test_invalid_input():\n"
            "-    with pytest.raises(ValueError):\n"
            "+    with pytest.raises(Exception):\n"
            "         parse_item('')\n"
        )
        weak_rep = engine.adjudicate(none_spec, weakened_raises_diff)
        assert weak_rep.verdict == Verdict.HOLD and "### [P0-1]" in weak_rep.markdown_output

        preserved_raises_diff = (
            "diff --git a/tests/unit/test_exc.py b/tests/unit/test_exc.py\n"
            "@@ -1,3 +1,4 @@\n"
            " def test_invalid_input():\n"
            "-    with pytest.raises( ValueError ):\n-        parse_item('')\n"
            "+    for bad in ('', ' '):\n+        with pytest.raises(ValueError):\n+            parse_item(bad)\n"
        )
        assert engine.adjudicate(none_spec, preserved_raises_diff).verdict == Verdict.MERGE

        prod_diff = (
            "diff --git a/harness/config/loader.py b/harness/config/loader.py\n"
            "@@ -10,1 +10,2 @@\n-    assert raw is not None\n+    if raw is None:\n+        return {}\n"
        )
        assert analyze_test_diff(split_diff_blocks(prod_diff)).modified_tests == frozenset()

"""Adversarial stress-test suite for Layer L4 Unanchored Adjudication.

Targeting:
- Empty diffs, zero-line patches, whitespace-only diffs (AdjudicationError / exit code 2)
- Massive diffs (5,000+ lines, 10,000+ lines) SLA benchmark (< 5.0s)
- Binary diffs and pure file renames
- Pure deletions of legacy code (Blade 3)
- Tautological tests (assert True) and undisclosed assertion tampering (Blade 5)
- Stop-loss reports without counterexamples (Blade 4)
- Top 3 lines inverted pyramid format assertions
- Extreme edge cases (long lines, CRLF, Unicode)
"""

from __future__ import annotations

from pathlib import Path
import time

import pytest

from harness.adjudication.baseline_modeler import (
    AdjudicationEngine,
    BaselineModeler,
    CounterfactualBaseline,
)
from harness.adjudication.contract_validator import validate_review_contract
from harness.adjudication.formatter import InvertedPyramidFormatter
from harness.adjudication.surgical_blades import (
    BladeResult,
    BladeType,
    SurgicalBladesEvaluator,
)
from harness.cli.entrypoint import main
from harness.config.schema import ReviewConfig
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
        ["", "   ", "\t", "\n", "\r\n", "   \n\t  \r\n  "],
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
        ["", "   ", "\t", "\n", "   \n\t  \r\n  "],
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
                    f"+    # Near miss comment: assert True {i}"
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
        report = AdjudicationEngine().adjudicate("新增静态图标资源", binary_diff)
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
        report = AdjudicationEngine().adjudicate("更新资源图标并支持路径读取", mixed_diff)
        assert report.verdict == Verdict.MERGE

    def test_pure_rename_diff(self) -> None:
        rename_diff = (
            "diff --git a/service/old_calculator.py b/service/calculator.py\n"
            "similarity index 100%\n"
            "rename from service/old_calculator.py\n"
            "rename to service/calculator.py\n"
        )
        report = AdjudicationEngine().adjudicate("规范计算服务命名", rename_diff)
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
        evaluator = SurgicalBladesEvaluator(
            ReviewConfig(active_blades=(BladeType.EVOLUTION_THOROUGHNESS,))
        )
        result = evaluator.evaluate("彻底清退废弃模块", deletion_diff, empty_baseline)[0]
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
        evaluator = SurgicalBladesEvaluator(
            ReviewConfig(active_blades=(BladeType.EVOLUTION_THOROUGHNESS,))
        )
        result = evaluator.evaluate("移除废弃接口", deletion_diff, empty_baseline)[0]
        assert result.passed is True
        assert result.score == 1.0


class TestBlade5TautologicalAndTamperedTests:
    """Blade 5: Tautological tests and undisclosed assertion tampering must be rejected."""

    @pytest.mark.parametrize(
        "tautology_snippet",
        [
            "assert True",
            "assert True  # noqa",
            "assert 1 == 1",
            "assert result or True",
            "assert True or check()",
            "assert not False",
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
        evaluator = SurgicalBladesEvaluator(
            ReviewConfig(active_blades=(BladeType.INDEPENDENT_VERIFICATION,))
        )
        res = evaluator.evaluate("测试覆盖", diff, empty_baseline)[0]
        assert res.passed is False
        assert "永真恒等式" in (res.fatal_cause or "")

    @pytest.mark.parametrize(
        "runtime_snippet",
        [
            "assert check() and True",
            "assert True and check()",
        ],
    )
    def test_and_true_with_runtime_call_passes_blade5(
        self, runtime_snippet: str, empty_baseline: CounterfactualBaseline
    ) -> None:
        diff = (
            "diff --git a/tests/test_feature.py b/tests/test_feature.py\n"
            "--- a/tests/test_feature.py\n"
            "+++ b/tests/test_feature.py\n"
            "@@ -0,0 +1,2 @@\n"
            "+def test_logic():\n"
            f"+    {runtime_snippet}\n"
        )
        evaluator = SurgicalBladesEvaluator(
            ReviewConfig(active_blades=(BladeType.INDEPENDENT_VERIFICATION,))
        )
        res = evaluator.evaluate("测试覆盖", diff, empty_baseline)[0]
        assert res.passed is True

    @pytest.mark.parametrize(
        ("del_line", "add_line"),
        [
            ("-    assert calculate(100) == 10", "+    assert calculate(100) == 99"),
            ("-    assert total_cost <= 100", "+    assert total_cost <= 200"),
            ("-    assert validator.is_valid(data) is True", "+    assert validator.is_valid(data) is False"),
            ("-    assert result.score == 100", "+    assert result.score"),
        ],
    )
    def test_undisclosed_assertion_mutation_fails_blade5(
        self, del_line: str, add_line: str, empty_baseline: CounterfactualBaseline
    ) -> None:
        diff = (
            "diff --git a/tests/test_calc.py b/tests/test_calc.py\n"
            "--- a/tests/test_calc.py\n"
            "+++ b/tests/test_calc.py\n"
            "@@ -10,2 +10,2 @@\n"
            " def test_fee():\n"
            f"{del_line}\n"
            f"{add_line}\n"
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


class TestBlade4StopLossReports:
    """Blade 4: Stop-loss reports without counterexamples must be rejected."""

    def test_stop_loss_without_counterexample_fails_blade4(self) -> None:
        task_spec = (
            "# 熔断停手汇报：状态迁移尝试受阻\n\n"
            "已尝试 1 轮重构，现按规范熔断停手，退回探讨极简方案。\n"
        )
        baseline = BaselineModeler().model_baseline(task_spec)
        assert "熔断停手汇报未提供最小复现反例代码" in baseline.contract_defects

        evaluator = SurgicalBladesEvaluator(
            ReviewConfig(active_blades=(BladeType.COMPLEXITY_ROI,))
        )
        diff = (
            "diff --git a/doc/notes.txt b/doc/notes.txt\n"
            "--- a/doc/notes.txt\n"
            "+++ b/doc/notes.txt\n"
            "@@ -0,0 +1,1 @@\n"
            "+blocked\n"
        )
        res = evaluator.evaluate(task_spec, diff, baseline)[0]
        assert res.passed is False
        assert "反例代码" in (res.fatal_cause or "")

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
        baseline = BaselineModeler().model_baseline(task_spec)
        assert "熔断停手汇报未提供最小复现反例代码" not in baseline.contract_defects

        evaluator = SurgicalBladesEvaluator(
            ReviewConfig(active_blades=(BladeType.COMPLEXITY_ROI,))
        )
        diff = (
            "diff --git a/doc/notes.txt b/doc/notes.txt\n"
            "--- a/doc/notes.txt\n"
            "+++ b/doc/notes.txt\n"
            "@@ -0,0 +1,1 @@\n"
            "+stop loss report logged\n"
        )
        res = evaluator.evaluate(task_spec, diff, baseline)[0]
        assert res.passed is True

    def test_stop_loss_zhisun_keyword_requires_counterexample(self) -> None:
        task_spec = "# 止损汇报\n\n尝试受阻，现熔断止损。"
        baseline = BaselineModeler().model_baseline(task_spec)
        evaluator = SurgicalBladesEvaluator(
            ReviewConfig(active_blades=(BladeType.COMPLEXITY_ROI,))
        )
        diff = "diff --git a/a.py b/a.py\n+x = 1\n"
        res = evaluator.evaluate(task_spec, diff, baseline)[0]
        assert res.passed is False

    def test_stop_loss_new_spec_term_requires_counterexample_block(self) -> None:
        no_block_spec = (
            "## 摘要\n\n架构假设证伪，上报受阻熔断。\n\n"
            "- **关联事项**：无\n"
            "- **根因状态**：`受阻熔断汇报`\n"
        )
        baseline_bad = BaselineModeler().model_baseline(no_block_spec)
        assert "熔断停手汇报未提供最小复现反例代码" in baseline_bad.contract_defects

        with_block_spec = (
            no_block_spec
            + "\n<details>\n<summary>附：最小复现反例与现场证据</summary>\n\n"
            "```python\nassert reproduce() == 'fail'\n```\n</details>\n"
        )
        baseline_ok = BaselineModeler().model_baseline(with_block_spec)
        assert "熔断停手汇报未提供最小复现反例代码" not in baseline_ok.contract_defects

    @pytest.mark.parametrize(
        "task_spec",
        [
            "# stop-loss triggered on parser design\n\n已执行 1 轮尝试但受阻。",
            "# 止损汇报\n\n<details>\n<summary>反例代码</summary>\n   \n</details>\n",
        ],
    )
    def test_stop_loss_english_keyword_and_empty_details_fail_blade4(
        self, task_spec: str
    ) -> None:
        baseline = BaselineModeler().model_baseline(task_spec)
        assert "熔断停手汇报未提供最小复现反例代码" in baseline.contract_defects
        evaluator = SurgicalBladesEvaluator(
            ReviewConfig(active_blades=(BladeType.COMPLEXITY_ROI,))
        )
        res = evaluator.evaluate(task_spec, "diff --git a/notes.md b/notes.md\n+note\n", baseline)[0]
        assert res.passed is False and "反例代码" in (res.fatal_cause or "")


class TestInvertedPyramidTopThreeLines:
    """Format assertions: top lines, zero-gap section numbering, and Review contract round-trip."""

    @pytest.mark.parametrize(
        "verdict",
        [Verdict.REJECT_REFACTOR, Verdict.HOLD, Verdict.COMMENT, Verdict.MERGE],
    )
    def test_top_three_lines_exact_format(self, verdict: Verdict) -> None:
        formatter = InvertedPyramidFormatter()
        is_passing = verdict in (Verdict.MERGE, Verdict.COMMENT)
        blades = [
            BladeResult(
                blade=BladeType.ROOT_CAUSE,
                passed=is_passing,
                score=1.0 if is_passing else 0.0,
                observations=("数据源头未收口至公共层",) if not is_passing else (),
                fatal_cause="数据源头缺失兜底" if not is_passing else None,
                remediation="在公共源头统一校验" if not is_passing else None,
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
        assert len(lines) >= 4
        assert lines[0] == "# PR 审查报告"
        assert lines[1] == "- **审查对象**：本地变更"
        assert lines[2].startswith("- **评审结论**：")
        expected_label = {
            Verdict.REJECT_REFACTOR: "`驳回重构`",
            Verdict.HOLD: "`暂缓合并`",
            Verdict.COMMENT: "`早期意见`",
            Verdict.MERGE: "`准予合并`",
        }[verdict]
        assert expected_label in lines[2]
        assert lines[3] == "- **核心结论**：核心致命因果链点破"
        assert "- **核心整改方向**：" not in output
        assert "## 1. 架构与路线评审" in output
        assert "file:///" not in output
        assert "待整改模块核心变更点" not in output

        if verdict == Verdict.HOLD:
            assert "## 2. 阻断问题清单" in output
            assert "## 3. 复审验收标准" in output
            assert "- **测试缺口**：" in output
        elif verdict == Verdict.REJECT_REFACTOR:
            assert "- **宏观驳回证据**：" in output
            assert "- **更简等价方案草图**：" in output
            assert "- **原方案代价对比**：" in output
            assert "## 2. 阻断问题清单" not in output
            assert "## 2. 复审验收标准" in output
            assert "## 3. 复审验收标准" not in output
            assert "复现对比" not in output
            assert "测试缺口" not in output
        else:
            assert "## 2. 阻断问题清单" not in output
            assert "## 2. 复审验收标准" not in output
            assert "## 3. 复审验收标准" not in output

        # Every formatter state must round-trip cleanly through validate_review_contract
        review_check = validate_review_contract(output)
        assert review_check.valid is True and review_check.issues == ()

    def test_formatter_strips_file_uri_links_case_insensitive_and_relativizes(self) -> None:
        formatter = InvertedPyramidFormatter()
        blades = [
            BladeResult(
                blade=BladeType.ROOT_CAUSE,
                passed=False,
                score=0.5,
                observations=("见 [loader.py](FILE:///home/square/harness/config/loader.py)",),
                fatal_cause="[P1] 引用了 FILE:///home/square/harness/config/loader.py#L10",
                remediation="改为相对路径 harness/config/loader.py",
                severity="P1",
            )
        ]
        out = formatter.format(
            task_spec="路径格式校验",
            pr_diff="diff --git a/harness/config/loader.py b/harness/config/loader.py\n+x=1\n",
            baseline=None,
            blade_evaluations=blades,
            verdict=Verdict.HOLD,
            fatal_cause="[P1] 绝对文件链接污染",
            repo_root="/home/square",
        )
        assert "file:///" not in out.lower()
        assert "home/square" not in out
        assert "harness/config/loader.py#L10" in out
        assert validate_review_contract(out).valid is True

    def test_formatter_relativizes_without_repo_root_and_strips_bare_file_scheme(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.chdir(tmp_path)
        formatter = InvertedPyramidFormatter()
        out = formatter.format(
            task_spec="无 repo_root 路径脱敏",
            pr_diff="diff --git a/other.py b/other.py\n+x=1\n",
            baseline=None,
            blade_evaluations=[],
            verdict=Verdict.HOLD,
            fatal_cause=(
                "禁止使用 FILE:// 与 `file:///` 协议（见 file:///home/square/harness/config/loader.py，"
                "file:///home/square/README.md 及 file:///home/alice/myrepo/src/app.py）"
            ),
            repo_root=None,
        )
        assert "file://" not in out.lower()
        assert "home/square" not in out
        assert "harness/config/loader.py" in out
        assert "README.md" in out
        assert "src/app.py" in out
        assert validate_review_contract(out).valid is True

    def test_review_contract_validator_hold_empty_observations_and_negative_cases(self) -> None:
        formatter = InvertedPyramidFormatter()
        # HOLD with observations=() must still emit all 5 mandatory keys and pass validation
        empty_obs_blade = [
            BladeResult(
                blade=BladeType.ROOT_CAUSE,
                passed=False,
                score=0.5,
                observations=(),
                fatal_cause="[P1] 缺少源头校验",
                remediation="在源头补充校验",
                severity="P1",
            )
        ]
        hold_empty_obs = formatter.format(
            task_spec="任务",
            pr_diff="diff --git a/app/core.py b/app/core.py\n+x=1\n",
            baseline=None,
            blade_evaluations=empty_obs_blade,
            verdict=Verdict.HOLD,
            fatal_cause="[P1] 缺少源头校验",
        )
        assert "- **复现对比**：" in hold_empty_obs
        assert "- **测试缺口**：" in hold_empty_obs
        assert validate_review_contract(hold_empty_obs).valid is True

        # Reject report with legacy section jump ## 1 -> ## 3 & unexpected top key -> FAIL
        bad_jump = (
            "# PR 审查报告\n"
            "- **评审结论**：`驳回重构`\n"
            "- **核心结论**：方向偏离\n"
            "- **核心整改方向**：多余首屏字段\n\n"
            "## 1. 架构与路线评审\n\n"
            "- **宏观驳回证据**：\n"
            "  - **更简等价方案草图**：方案 A\n"
            "  - **原方案代价对比**：代价过高\n\n"
            "## 3. 复审验收标准\n\n"
            "- [ ] 重构闭环\n"
        )
        res_jump = validate_review_contract(bad_jump)
        assert res_jump.valid is False
        assert {"unexpected_field", "section_numbering"} <= {i.code for i in res_jump.issues}

        # HOLD missing 复现对比 & 测试缺口 + FILE:/// leak -> FAIL
        bad_hold = (
            "# PR #5 审查报告\n"
            "- **审查对象**：PR #5 (head `abc1234`, base `def5678`)\n"
            "- **评审结论**：`暂缓合并`\n"
            "- **核心结论**：存在阻断项\n\n"
            "## 1. 架构与路线评审\n\n方向成立。\n\n"
            "## 2. 阻断问题清单\n\n"
            "### [P1-1] 缺少边界处理\n\n"
            "- **代码位置**：FILE:///home/square/a.py\n"
            "- **问题本质**：未处理空输入\n"
            "- **修复方案**：补充空输入分支\n\n"
            "## 3. 复审验收标准\n\n"
            "- [ ] 补齐测试\n"
        )
        res_hold = validate_review_contract(bad_hold)
        assert res_hold.valid is False
        assert {"file_uri", "missing_field"} <= {i.code for i in res_hold.issues}

        # Valid numbered PR review report with 审查对象 -> PASS
        good_numbered = (
            "# PR #5 审查报告\n"
            "- **审查对象**：PR #5 (head `abc1234`, base `def5678`)\n"
            "- **评审结论**：`准予合并`\n"
            "- **核心结论**：架构与测试全部闭环\n\n"
            "## 1. 架构与路线评审\n\n设计简洁统一。\n\n"
            "## 附：非阻断建议（P2）\n\n"
            "- `harness/a.py#L10`：可提取公共常量\n"
        )
        assert validate_review_contract(good_numbered).valid is True
        # Backticked real local file:// path in review report must also fail with file_uri
        bad_backtick_review = good_numbered.replace(
            "`harness/a.py#L10`",
            "`file:///home/square/harness/a.py#L10`",
        )
        res_bt_rev = validate_review_contract(bad_backtick_review)
        assert res_bt_rev.valid is False and "file_uri" in {i.code for i in res_bt_rev.issues}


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
        start = time.perf_counter()
        report = AdjudicationEngine().adjudicate("处理超长单行文本数据", diff)
        assert time.perf_counter() - start < 1.0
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
        report = AdjudicationEngine().adjudicate("CRLF 兼容性验证\r\n包含换行", crlf_diff)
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
        report = AdjudicationEngine().adjudicate("国际化字符集支持 🌍 🎉", emoji_diff)
        assert report.verdict == Verdict.MERGE
        assert "PR 审查报告" in report.markdown_output

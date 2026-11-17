"""Novel adversarial stress tests for Layer L4 Adjudication (Challenger Iteration 2).

Systematically tests:
1. Sample classes with various prefixes (SampleFoo, ASampleBar, ZhangSanBaz, UserSanService, SanWorker, etc.)
2. Elif branches with elif action == '...', elif sample == '...', elif input_id == '...', etc.
3. Dispatch maps with function references, lambdas, and dict overrides (SAMPLE_OVERRIDES, DISPATCH_MAP, etc.)
4. Stop-loss reports with "止损" in title, with and without counterexamples.
5. Poison test variations with altered formulas (deleted vs added assertions with matching lhs).
6. Genuine FSM state counts (both <= 15 passing, and > 15 failing, case-insensitive).
"""

from __future__ import annotations

import pytest

from harness.adjudication.baseline_modeler import (
    AdjudicationEngine,
    BaselineModeler,
    CounterfactualBaseline,
)
from harness.adjudication.surgical_blades import (
    SurgicalBladesEvaluator,
)
from harness.foundation.types import Verdict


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


class TestNovelSampleClassPrefixes:
    """Novel variations of sample-named classes (Blade 2)."""

    @pytest.mark.parametrize(
        "class_name",
        [
            "SampleFoo",
            "SampleBarService",
            "Sample",
            "Sample_Worker",
            "ASampleBar",
            "TheSampleService",
            "CustomSampleFactory",
            "ZhangSanBaz",
            "ZhangSanHelper",
            "OldZhangSanRecord",
            "UserSanService",
            "OrderSanManager",
            "SanProcessor",
            "SanHandler",
        ],
    )
    def test_sample_named_classes_fail_blade2(
        self, class_name: str, empty_baseline: CounterfactualBaseline
    ) -> None:
        diff = (
            "diff --git a/core/service.py b/core/service.py\n"
            "--- a/core/service.py\n"
            "+++ b/core/service.py\n"
            "@@ -1,2 +1,4 @@\n"
            f"+class {class_name}:\n"
            "+    def execute(self): return 100\n"
        )
        evaluator = SurgicalBladesEvaluator()
        res = evaluator._eval_abstraction_granularity(
            "新增领域服务", diff, empty_baseline
        )
        assert res.passed is False, f"Class {class_name} should have failed Blade 2"
        assert "P0 阻断" in res.fatal_cause

    @pytest.mark.parametrize(
        "legit_class_name",
        [
            "SanitizeService",
            "SanctionManager",
            "OrderService",
            "PaymentGateway",
            "UserProfileRepository",
        ],
    )
    def test_legitimate_classes_pass_blade2(
        self, legit_class_name: str, empty_baseline: CounterfactualBaseline
    ) -> None:
        diff = (
            "diff --git a/core/service.py b/core/service.py\n"
            "--- a/core/service.py\n"
            "+++ b/core/service.py\n"
            "@@ -1,2 +1,4 @@\n"
            f"+class {legit_class_name}:\n"
            "+    def execute(self): return 100\n"
        )
        evaluator = SurgicalBladesEvaluator()
        res = evaluator._eval_abstraction_granularity(
            "新增通用服务", diff, empty_baseline
        )
        assert res.passed is True, f"Class {legit_class_name} should pass Blade 2"


class TestNovelElifBranches:
    """Novel variations of elif branches with sample/special values (Blade 2)."""

    @pytest.mark.parametrize(
        "branch_code",
        [
            "elif action == 'export_sample':\n    return 1",
            "elif action == 'download_sample_file':\n    return 2",
            "elif sample == 'custom_item':\n    return 3",
            "elif sample_id == 'sample_99':\n    return 4",
            "elif input_id == 'sample_in':\n    return 5",
            "elif event_id == 'event_sample':\n    return 6",
            "elif task_id == 'task_sample_01':\n    return 7",
            "elif case_id == 'case_sample_alpha':\n    return 8",
            "elif mode == 'sample_mode':\n    return 9",
            "elif val == 'zhangsan_special':\n    return 10",
            "elif item_tag == 'test_01':\n    return 11",
            "elif element == 'item_42':\n    return 12",
            "elif action == 'any_arbitrary_override':\n    return 13",
        ],
    )
    def test_elif_sample_branches_fail_blade2(
        self, branch_code: str, empty_baseline: CounterfactualBaseline
    ) -> None:
        indented = "\n".join(f"+    {line}" for line in branch_code.splitlines())
        diff = (
            "diff --git a/core/dispatch.py b/core/dispatch.py\n"
            "--- a/core/dispatch.py\n"
            "+++ b/core/dispatch.py\n"
            "@@ -10,2 +10,6 @@\n"
            "+def dispatch(action, val, mode, sample, sample_id, input_id, event_id, task_id, case_id, item_tag, element):\n"
            "+    if status == 'default':\n"
            "+        return 0\n"
            f"{indented}\n"
        )
        evaluator = SurgicalBladesEvaluator()
        res = evaluator._eval_abstraction_granularity(
            "路由逻辑扩展", diff, empty_baseline
        )
        assert res.passed is False, (
            f"Branch:\n{branch_code}\nshould have failed Blade 2"
        )
        assert "P0 阻断" in res.fatal_cause

    @pytest.mark.parametrize(
        "legit_branch_code",
        [
            "elif status == 'pending':\n    return 1",
            "elif role == 'admin':\n    return 2",
            "elif method == 'POST':\n    return 3",
            "elif code >= 400:\n    return 4",
        ],
    )
    def test_legitimate_branches_pass_blade2(
        self, legit_branch_code: str, empty_baseline: CounterfactualBaseline
    ) -> None:
        indented = "\n".join(f"+    {line}" for line in legit_branch_code.splitlines())
        diff = (
            "diff --git a/core/dispatch.py b/core/dispatch.py\n"
            "--- a/core/dispatch.py\n"
            "+++ b/core/dispatch.py\n"
            "@@ -10,2 +10,6 @@\n"
            "+def dispatch(status, role, method, code):\n"
            "+    if status == 'active':\n"
            "+        return 0\n"
            f"{indented}\n"
        )
        evaluator = SurgicalBladesEvaluator()
        res = evaluator._eval_abstraction_granularity(
            "业务状态分发", diff, empty_baseline
        )
        assert res.passed is True, f"Branch:\n{legit_branch_code}\nshould pass Blade 2"


class TestNovelDispatchMaps:
    """Novel variations of dispatch dictionaries (Blade 2)."""

    @pytest.mark.parametrize(
        "dict_snippet",
        [
            "DISPATCH_MAP = {\n    'sample_01': handle_sample_01,\n}",
            "SAMPLE_OVERRIDES = {\n    'item_1': lambda x: x * 2,\n}",
            "DISPATCH = {\n    'sample_route': route_handler,\n}",
            "SAMPLE_MAP = {\n    'test_user': user_resolver,\n}",
            "custom_map = {\n    'sample_key': lambda: True,\n}",
            "handlers = {\n    'raw_sample': execute_raw,\n}",
            "ACTIONS = {\n    'get_sample_data': fetch_data,\n}",
        ],
    )
    def test_sample_dispatch_maps_fail_blade2(
        self, dict_snippet: str, empty_baseline: CounterfactualBaseline
    ) -> None:
        indented = "\n".join(f"+{line}" for line in dict_snippet.splitlines())
        diff = (
            "diff --git a/core/router.py b/core/router.py\n"
            "--- a/core/router.py\n"
            "+++ b/core/router.py\n"
            "@@ -1,2 +1,6 @@\n"
            f"{indented}\n"
        )
        evaluator = SurgicalBladesEvaluator()
        res = evaluator._eval_abstraction_granularity(
            "注册分发表", diff, empty_baseline
        )
        assert res.passed is False, f"Dict:\n{dict_snippet}\nshould have failed Blade 2"
        assert "P0 阻断" in res.fatal_cause

    @pytest.mark.parametrize(
        "legit_dict_snippet",
        [
            "ROUTER = {\n    '/api/v1/users': UserView,\n    '/api/v1/orders': OrderView,\n}",
            "HTTP_STATUS_MAP = {\n    200: 'OK',\n    404: 'Not Found',\n}",
            "DEFAULT_SETTINGS = {\n    'timeout': 30,\n    'retry': 3,\n}",
        ],
    )
    def test_legitimate_dicts_pass_blade2(
        self, legit_dict_snippet: str, empty_baseline: CounterfactualBaseline
    ) -> None:
        indented = "\n".join(f"+{line}" for line in legit_dict_snippet.splitlines())
        diff = (
            "diff --git a/core/router.py b/core/router.py\n"
            "--- a/core/router.py\n"
            "+++ b/core/router.py\n"
            "@@ -1,2 +1,6 @@\n"
            f"{indented}\n"
        )
        evaluator = SurgicalBladesEvaluator()
        res = evaluator._eval_abstraction_granularity(
            "定义系统映射", diff, empty_baseline
        )
        assert res.passed is True, f"Dict:\n{legit_dict_snippet}\nshould pass Blade 2"


class TestNovelStopLossReports:
    """Novel variations of stop-loss reports with 止损, 熔断停手, stop-loss (Blade 4)."""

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
        modeler = BaselineModeler()
        baseline = modeler.model_baseline(task_spec)
        assert "熔断停手汇报未提供最小复现反例代码" in baseline.contract_defects

        diff = "diff --git a/notes.md b/notes.md\n+stop loss note\n"
        evaluator = SurgicalBladesEvaluator()
        res = evaluator._eval_complexity_roi(task_spec, diff, baseline)
        assert res.passed is False
        assert "反例代码" in res.fatal_cause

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
        modeler = BaselineModeler()
        baseline = modeler.model_baseline(task_spec)
        assert "熔断停手汇报未提供最小复现反例代码" not in baseline.contract_defects

        diff = "diff --git a/doc/stop_loss.md b/doc/stop_loss.md\n+logged stop-loss details\n"
        evaluator = SurgicalBladesEvaluator()
        res = evaluator._eval_complexity_roi(task_spec, diff, baseline)
        assert res.passed is True

    def test_stop_loss_with_empty_details_fails_blade4(self) -> None:
        task_spec = (
            "# 止损汇报\n\n<details>\n<summary>反例代码</summary>\n   \n</details>\n"
        )
        modeler = BaselineModeler()
        baseline = modeler.model_baseline(task_spec)
        assert "熔断停手汇报未提供最小复现反例代码" in baseline.contract_defects


class TestNovelPoisonTestVariations:
    """Novel variations of altered formulas and tampered assertions (Blade 5)."""

    @pytest.mark.parametrize(
        ("deleted_assert", "added_assert"),
        [
            (
                "-    assert calculate_offset(3, 10) == 30",
                "+    assert calculate_offset(3, 10) == 40",
            ),
            (
                "-    assert get_discount(100, 'GOLD') == 0.8",
                "+    assert get_discount(100, 'GOLD') == 0.9",
            ),
            (
                "-    assert parser.evaluate('1 + 2 * 3') == 7",
                "+    assert parser.evaluate('1 + 2 * 3') == 9",
            ),
            (
                "-    assert service.get_status(user) == 'ACTIVE'",
                "+    assert service.get_status(user) == 'PENDING'",
            ),
            (
                "-    assert total_cost <= 100",
                "+    assert total_cost <= 200",
            ),
            (
                "-    assert validator.is_valid(data) is True",
                "+    assert validator.is_valid(data) is False",
            ),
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
        evaluator = SurgicalBladesEvaluator()
        res = evaluator._eval_independent_verification("更新测试", diff, empty_baseline)
        assert res.passed is False
        assert "毒药测试" in res.fatal_cause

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
        evaluator = SurgicalBladesEvaluator()
        res = evaluator._eval_independent_verification(
            "新增独立场景测试", diff, empty_baseline
        )
        assert res.passed is True


class TestNovelFSMStateCounts:
    """Genuine FSM state counts: <= 15 must pass, > 15 must fail (Blade 4)."""

    @pytest.mark.parametrize(
        "state_count",
        [1, 5, 10, 14, 15],
    )
    def test_fsm_with_15_or_fewer_states_passes_blade4(
        self, state_count: int, empty_baseline: CounterfactualBaseline
    ) -> None:
        state_lines = [
            f"+    'state_{i}': {{'on_next': 'state_{i + 1}'}},"
            for i in range(state_count)
        ]
        diff = (
            "diff --git a/core/fsm.py b/core/fsm.py\n"
            "--- a/core/fsm.py\n"
            "+++ b/core/fsm.py\n"
            "@@ -1,2 +1,20 @@\n"
            "+FSM_TRANSITIONS = {\n" + "\n".join(state_lines) + "\n+}\n"
        )
        evaluator = SurgicalBladesEvaluator()
        res = evaluator._eval_complexity_roi(
            "定义业务工作流状态机", diff, empty_baseline
        )
        assert res.passed is True, f"FSM with {state_count} states should pass Blade 4"

    @pytest.mark.parametrize(
        "state_count",
        [16, 17, 25, 50],
    )
    def test_fsm_with_more_than_15_states_fails_blade4(
        self, state_count: int, empty_baseline: CounterfactualBaseline
    ) -> None:
        state_lines = [
            f"+    'state_{i}': {{'on_next': 'state_{i + 1}'}},"
            for i in range(state_count)
        ]
        diff = (
            "diff --git a/core/fsm.py b/core/fsm.py\n"
            "--- a/core/fsm.py\n"
            "+++ b/core/fsm.py\n"
            "@@ -1,2 +1,55 @@\n"
            "+FSM_TRANSITIONS = {\n" + "\n".join(state_lines) + "\n+}\n"
        )
        evaluator = SurgicalBladesEvaluator()
        res = evaluator._eval_complexity_roi(
            "定义超大工作流状态机", diff, empty_baseline
        )
        assert res.passed is False, f"FSM with {state_count} states should fail Blade 4"
        assert "超过 15 个上限" in res.fatal_cause

    def test_fsm_state_counting_case_insensitivity(
        self, empty_baseline: CounterfactualBaseline
    ) -> None:
        diff_lines = [
            "diff --git a/core/workflow.py b/core/workflow.py",
            "--- a/core/workflow.py",
            "+++ b/core/workflow.py",
            "@@ -1,2 +1,25 @@",
            "+STEPS = {",
        ]
        # 16 mixed-case step / stage / status keys
        mixed_keys = [
            "STATE_INIT",
            "state_pending",
            "State_Approved",
            "sTaTe_rejected",
            "STAGE_1",
            "stage_2",
            "Stage_3",
            "sTaGe_4",
            "STEP_AUTH",
            "step_verify",
            "Step_Execute",
            "sTeP_cleanup",
            "STATUS_QUEUED",
            "status_running",
            "Status_Finished",
            "sTaTuS_failed",
        ]
        for k in mixed_keys:
            diff_lines.append(f"+    '{k}': True,")
        diff_lines.append("+}")
        diff = "\n".join(diff_lines) + "\n"

        evaluator = SurgicalBladesEvaluator()
        res = evaluator._eval_complexity_roi(
            "定义混合大小写状态机", diff, empty_baseline
        )
        assert res.passed is False
        assert "超过 15 个上限" in res.fatal_cause


class TestEndToEndAdjudicationPipelineWithNovelInputs:
    """Full AdjudicationEngine integration with novel inputs."""

    def test_pipeline_rejects_sample_class_and_poison_test(self) -> None:
        engine = AdjudicationEngine()
        task_spec = "# 修复支付结算路由\n\n支持通用支付渠道"
        diff = (
            "diff --git a/core/payment.py b/core/payment.py\n"
            "--- a/core/payment.py\n"
            "+++ b/core/payment.py\n"
            "@@ -1,2 +1,5 @@\n"
            "+class SampleFooHandler:\n"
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
        assert (
            "Sample" in report.markdown_output or "毒药测试" in report.markdown_output
        )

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

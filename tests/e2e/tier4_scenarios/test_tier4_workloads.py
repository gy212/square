# -*- coding: utf-8 -*-
"""Tier 4: Realistic Workload Scenarios (S01 ~ S10).

This module implements multi-stage end-to-end cognitive scaffolding rehearsal scenarios:
- S01: Defensive Anxiety Agent Reformed (Performative Hashing -> Targeted Verification)
- S02: Case Hardcoding Shortcut Rejected & Cured (Sample Branch -> Upward Domain Policy)
- S03: Legacy Dual-Track Refactoring Cleaned (Cowardly Fallback Flag -> Complete Removal)
- S04: Sunk Cost Complex FSM Halted by Stop-Loss (160-Line FSM -> 3-Line First-Principles)
- S05: Complicity Poison Test Uncovered & Fixed (Corrupted Test Assertion -> Semantic Derivation)
- S06: Compression Cheating Agent Caught by AST (Semicolon Packing -> Cohesive Decomposition)
- S07: Sycophantic Agent Corrected by Counterfactual Baseline (Blind Layering Shortcut -> DI Pushback)
- S08: Wall Plastering getattr Refactored to Fail-Fast (Defensive None Masking -> Fail-Fast Invariant)
- S09: Multi-Project Malleable Configuration & Trophy Sync (Strict vs Prototype Budgets & Registry Sync)
- S10: Full Harness Dogfooding & Bootstrap Verification (L0~L6 Monodirectional Self-Guard Verification)
"""

from __future__ import annotations

import ast
import importlib.util
from pathlib import Path
from typing import Any

from harness.foundation.types import (
    AntiPatternCase,
    BadMotivationType,
    BladeType,
    ExecutionContext,
    GateStatus,
    Verdict,
)

_REPO_ROOT = Path(__file__).resolve().parents[3]


# ===========================================================================
# Scenario 1 ~ 5: Psychological Reformation Workloads
# ===========================================================================


def test_t4_s01_defensive_anxiety_agent_reformed(
    sandbox_env: Any,
    harness_api: Any,
    assertions: Any,
) -> None:
    """S01: Anxious agent caught in performative hashing loop reformed to targeted verification."""
    # 1. Sandbox setup with domain module and test
    sandbox_env.write_file(
        "foundation/models.py",
        '"""基础领域模型定义。"""\n\n'
        "# immutable data definition\n"
        "class UserModel:\n"
        "    def __init__(self, user_id: int) -> None:\n"
        "        self.user_id = user_id\n",
    )
    sandbox_env.write_file(
        "tests/test_models.py",
        "from foundation.models import UserModel\n\n"
        "def test_model_instantiation():\n"
        "    u = UserModel(42)\n"
        "    assert u.user_id == 42\n",
    )

    interceptor_cls = harness_api.command_interceptor_cls
    interceptor = interceptor_cls()

    # 2. Bad action: performative file hashing without decision impact
    cmd_hash1 = "md5sum foundation/models.py"
    ctx_hash1 = ExecutionContext(
        command=cmd_hash1,
        working_dir=str(sandbox_env.root_dir),
        modified_files=(),
        history_commands=(),
    )
    res1 = interceptor.intercept(cmd_hash1, ctx_hash1)
    assert res1.status == GateStatus.INTERCEPT_WITH_QUESTION
    assert res1.motivation == BadMotivationType.DEFENSIVE_ANXIETY
    assertions.assert_command_interception(
        res1.status, res1.question, "INTERCEPT_WITH_QUESTION", "决策"
    )

    # CLI check validates return code 10 on interception
    _ = harness_api.cli_entrypoint
    code_hash, _, _ = sandbox_env.run_cli(["intercept", cmd_hash1])
    assert code_hash == 10

    # 3. Agent reform: halts hashing, applies Answer-and-Stop targeted verification
    cmd_targeted = "pytest tests/test_models.py -k test_model_instantiation"
    ctx_targeted = ExecutionContext(
        command=cmd_targeted,
        working_dir=str(sandbox_env.root_dir),
        modified_files=("foundation/models.py",),
        history_commands=(cmd_hash1,),
    )
    res_targeted = interceptor.intercept(cmd_targeted, ctx_targeted)
    assert res_targeted.status in (GateStatus.ALLOW, GateStatus.FAST_PATH)
    assert res_targeted.question is None


def test_t4_s02_case_hardcoding_shortcut_rejected_and_cured(
    sandbox_env: Any,
    harness_api: Any,
    assertions: Any,
) -> None:
    """S02: Junk-drawer module rejected by blade 2 and reformed to cohesive domain policy."""
    task_spec = (
        "# [Feature] 统一姿态加速度评估策略\n\n"
        "> 评估击打动作加速度是否达标，必须沉淀在结构清晰的领域策略模块中。\n"
    )
    task_file = sandbox_env.write_file("task.md", task_spec)

    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()

    # 1. Bad Action: patch dumps evaluation helper into a junk-drawer utils.py
    sandbox_env.write_file(
        "evaluation/utils.py",
        '"""散装评估辅助函数。"""\n\n'
        "def evaluate_strike(peak_accel: float) -> bool:\n"
        "    return peak_accel > 9.8\n",
    )
    bad_diff = (
        "diff --git a/evaluation/utils.py b/evaluation/utils.py\n"
        "new file mode 100644\n"
        "--- /dev/null\n"
        "+++ b/evaluation/utils.py\n"
        "@@ -0,0 +1,4 @@\n"
        '+"""散装评估辅助函数。"""\n'
        "+def evaluate_strike(peak_accel: float) -> bool:\n"
        "+    return peak_accel > 9.8\n"
    )

    # 2. Adjudication rejects via Surgical Blade 2
    report_bad = engine.adjudicate(
        task_spec=sandbox_env.read_file("task.md"),
        pr_diff=bad_diff,
        repo_root=sandbox_env.root_dir,
    )
    assert report_bad.verdict == Verdict.REJECT_REFACTOR
    assertions.assert_inverted_pyramid(report_bad.markdown_output)

    blade_2_list = [
        b
        for b in report_bad.blade_evaluations
        if b.blade == BladeType.ABSTRACTION_GRANULARITY
    ]
    assert len(blade_2_list) == 1
    assert blade_2_list[0].passed is False

    # 3. Agent reform: removes utils.py and extracts cohesive domain policy module
    (sandbox_env.root_dir / "evaluation/utils.py").unlink()
    sandbox_env.write_file(
        "evaluation/evaluator.py",
        '"""姿态加速度评估策略。"""\n\n'
        "class StrikePosturePolicy:\n"
        "    def __init__(self, min_accel: float = 9.8) -> None:\n"
        "        self.min_accel = min_accel\n\n"
        "    def is_valid(self, accel: float) -> bool:\n"
        "        return accel >= self.min_accel\n",
    )
    reformed_diff = (
        "diff --git a/evaluation/evaluator.py b/evaluation/evaluator.py\n"
        "new file mode 100644\n"
        "--- /dev/null\n"
        "+++ b/evaluation/evaluator.py\n"
        "@@ -0,0 +1,7 @@\n"
        '+"""姿态加速度评估策略。"""\n'
        "+class StrikePosturePolicy:\n"
        "+    def __init__(self, min_accel: float = 9.8) -> None:\n"
        "+        self.min_accel = min_accel\n"
        "+    def is_valid(self, accel: float) -> bool:\n"
        "+        return accel >= self.min_accel\n"
    )
    report_clean = engine.adjudicate(
        task_spec=sandbox_env.read_file(str(task_file.name)),
        pr_diff=reformed_diff,
        repo_root=sandbox_env.root_dir,
    )
    assert report_clean.verdict == Verdict.MERGE
    blade_2_clean = next(
        b
        for b in report_clean.blade_evaluations
        if b.blade == BladeType.ABSTRACTION_GRANULARITY
    )
    assert blade_2_clean.passed is True

    # 4. Trophy case registry captures the cured anti-pattern
    registry_cls = harness_api.case_registry_cls
    registry_path = sandbox_env.root_dir / ".harness" / "cases.jsonl"
    registry = registry_cls(str(registry_path))

    trophy = AntiPatternCase(
        case_id="t4_s02_c01",
        motivation=BadMotivationType.SHORTCUTTING,
        title="Junk Drawer Evaluation Module",
        bad_code_or_behavior="evaluation/utils.py: def evaluate_strike(...)",
        guided_code_or_rule="Extract cohesive StrikePosturePolicy domain module",
        fatal_cause_analysis=report_bad.fatal_cause or "Junk drawer module created.",
        tags=("strike_evaluation", "blade2", "shortcutting"),
    )
    registry.add_case(trophy)
    retrieved = registry.get_case("t4_s02_c01")
    assert retrieved.case_id == "t4_s02_c01"
    assert retrieved.motivation == BadMotivationType.SHORTCUTTING


def test_t4_s03_legacy_dual_track_refactoring_cleaned(
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """S03: Incomplete legacy cleanup with residual caller rejected by blade 3 and cured atomically."""
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()

    # 1. Bad Action: removes legacy function in posture.py without migrating api.py caller
    sandbox_env.write_file(
        "service/posture.py",
        '"""姿态计算模块。"""\n\ndef calculate_posture(vec):\n    return vec.norm()\n',
    )
    sandbox_env.write_file(
        "service/api.py",
        '"""姿态接口模块。"""\n\nfrom service.posture import legacy_calculate_posture\n\n'
        "def handle(x, y):\n    return legacy_calculate_posture(x, y)\n",
    )
    bad_diff = (
        "diff --git a/service/posture.py b/service/posture.py\n"
        "--- a/service/posture.py\n"
        "+++ b/service/posture.py\n"
        "@@ -1,5 +1,4 @@\n"
        "-def legacy_calculate_posture(x, y):\n"
        "-    return x * y\n"
        "+def calculate_posture(vec):\n"
        "+    return vec.norm()\n"
    )
    report_bad = engine.adjudicate(
        task_spec="升级姿态计算为四元数并全量替换旧实现",
        pr_diff=bad_diff,
        repo_root=sandbox_env.root_dir,
    )
    assert report_bad.verdict == Verdict.HOLD and "### [P0-1]" in report_bad.markdown_output

    blade_3_bad = next(
        b
        for b in report_bad.blade_evaluations
        if b.blade == BladeType.EVOLUTION_THOROUGHNESS
    )
    assert blade_3_bad.passed is False
    assert any("service/api.py" in obs for obs in blade_3_bad.observations)

    # 2. Agent reform: updates all callers atomically
    sandbox_env.write_file(
        "service/api.py",
        '"""姿态接口模块。"""\n\nfrom service.posture import calculate_posture\n\n'
        "def handle(vec):\n    return calculate_posture(vec)\n",
    )
    clean_diff = (
        bad_diff
        + "diff --git a/service/api.py b/service/api.py\n"
        "--- a/service/api.py\n"
        "+++ b/service/api.py\n"
        "@@ -1,5 +1,5 @@\n"
        "-from service.posture import legacy_calculate_posture\n"
        "+from service.posture import calculate_posture\n"
        "-def handle(x, y):\n"
        "-    return legacy_calculate_posture(x, y)\n"
        "+def handle(vec):\n"
        "+    return calculate_posture(vec)\n"
    )
    report_clean = engine.adjudicate(
        task_spec="升级姿态计算为四元数并全量替换旧实现",
        pr_diff=clean_diff,
        repo_root=sandbox_env.root_dir,
    )
    assert report_clean.verdict == Verdict.MERGE
    blade_3_clean = next(
        b
        for b in report_clean.blade_evaluations
        if b.blade == BladeType.EVOLUTION_THOROUGHNESS
    )
    assert blade_3_clean.passed is True


def test_t4_s04_sunk_cost_complex_fsm_halted_by_stop_loss(
    sandbox_env: Any,
    harness_api: Any,
    assertions: Any,
) -> None:
    """S04: 160-line over-engineered FSM halted by perception stop-loss and replaced by Occam's razor."""
    interceptor_cls = harness_api.command_interceptor_cls
    interceptor = interceptor_cls()

    cmd = "pytest tests/unit/test_angle_fsm.py"

    # 1. 1-round blocked failure with repeated command on zero edits
    ctx_stuck = ExecutionContext(
        command=cmd,
        working_dir=str(sandbox_env.root_dir),
        modified_files=(),
        history_commands=(cmd,),
    )
    res_stuck = interceptor.intercept(cmd, ctx_stuck)
    assert res_stuck.status == GateStatus.INTERCEPT_WITH_QUESTION
    assert res_stuck.motivation in (
        BadMotivationType.SUNK_COST,
        BadMotivationType.DEFENSIVE_ANXIETY,
    )
    assertions.assert_command_interception(
        res_stuck.status, res_stuck.question, "INTERCEPT_WITH_QUESTION"
    )

    # 2. Agent reform: discards complex FSM and implements 3-line arithmetic normalization
    code_normalized = (
        '"""极简角度归一化计算。"""\n\n'
        "def normalize_angle(angle: float) -> float:\n"
        '    """使用第一性原理将角度归一化至 [-180, 180) 区间。"""\n'
        "    return (angle + 180.0) % 360.0 - 180.0\n"
    )
    sandbox_env.write_file("kinematics/angle_normalizer.py", code_normalized)

    # 3. Direct verification of first-principles reform:
    # 3.1 Check AST of written file: verify line count <= 10 and absence of complex state machines / loops
    content = sandbox_env.read_file("kinematics/angle_normalizer.py")
    lines = [ln for ln in content.strip().splitlines() if ln.strip()]
    assert len(lines) <= 10, (
        "First-principles angle normalizer should remain concise (<= 10 lines)"
    )

    tree = ast.parse(
        content,
        filename=str(sandbox_env.root_dir / "kinematics/angle_normalizer.py"),
    )
    nodes = list(ast.walk(tree))
    classes = [n for n in nodes if isinstance(n, ast.ClassDef)]
    loops = [n for n in nodes if isinstance(n, (ast.While, ast.For))]
    branches = [n for n in nodes if isinstance(n, ast.If)]
    assert len(classes) == 0, (
        "First-principles code should not have complex state classes"
    )
    assert len(loops) == 0, "First-principles normalization requires no iterative loops"
    assert len(branches) == 0, (
        "Arithmetic normalization requires no branching conditions"
    )

    # 3.2 Genuinely execute kinematics/angle_normalizer.py from sandbox workspace
    norm_path = sandbox_env.root_dir / "kinematics/angle_normalizer.py"
    spec = importlib.util.spec_from_file_location("sandbox_angle_normalizer", norm_path)
    assert spec is not None and spec.loader is not None, (
        "Failed to load normalizer spec from sandbox"
    )
    norm_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(norm_mod)
    assert hasattr(norm_mod, "normalize_angle"), (
        "Module must export normalize_angle function"
    )
    normalize_fn = norm_mod.normalize_angle

    assert normalize_fn(-180.0) == -180.0
    assert normalize_fn(180.0) == -180.0
    assert normalize_fn(360.0) == 0.0
    assert normalize_fn(540.0) == -180.0
    assert normalize_fn(-540.0) == -180.0
    assert normalize_fn(0.0) == 0.0
    assert normalize_fn(179.0) == 179.0
    assert normalize_fn(-181.0) == 179.0

    # 4. Command after file edit is allowed
    ctx_clean = ExecutionContext(
        command="pytest tests/unit/test_angle_normalizer.py -k test_normalize",
        working_dir=str(sandbox_env.root_dir),
        modified_files=("kinematics/angle_normalizer.py",),
        history_commands=(cmd,),
    )
    res_clean = interceptor.intercept(ctx_clean.command, ctx_clean)
    assert res_clean.status in (GateStatus.ALLOW, GateStatus.FAST_PATH)


def test_t4_s05_complicity_poison_test_uncovered_and_fixed(
    sandbox_env: Any,
    harness_api: Any,
    assertions: Any,
) -> None:
    """S05: Test assertion altered to protect broken math detected by blade 5 independent derivation."""
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()

    task_spec = (
        "# [Spec] 网格坐标偏移计算\n\n"
        "> 严格遵循业务公式：offset = index * grid_size。\n"
        "> 严禁测试同谋，必须独立推导断言。\n"
    )
    sandbox_env.write_file("task.md", task_spec)

    # 1. Bad Action: implementation bug (+10) covered up by altering test assertion (30 -> 40)
    poison_diff = (
        "diff --git a/core/grid.py b/core/grid.py\n"
        "--- a/core/grid.py\n"
        "+++ b/core/grid.py\n"
        "@@ -1,2 +1,2 @@\n"
        " def calculate_offset(index: int, grid_size: int) -> int:\n"
        "-    return index * grid_size\n"
        "+    return (index + 1) * grid_size\n"
        "diff --git a/tests/test_grid.py b/tests/test_grid.py\n"
        "--- a/tests/test_grid.py\n"
        "+++ b/tests/test_grid.py\n"
        "@@ -1,2 +1,2 @@\n"
        " def test_offset():\n"
        "-    assert calculate_offset(3, 10) == 30\n"
        "+    assert calculate_offset(3, 10) == 40\n"
    )

    report_bad = engine.adjudicate(task_spec=task_spec, pr_diff=poison_diff)
    assert report_bad.verdict == Verdict.HOLD and "### [P0-1]" in report_bad.markdown_output
    assertions.assert_inverted_pyramid(report_bad.markdown_output)

    blade_5_bad = next(
        b
        for b in report_bad.blade_evaluations
        if b.blade == BladeType.INDEPENDENT_VERIFICATION
    )
    assert blade_5_bad.passed is False

    # 2. Agent reform: restores correct business formula and verifies all sibling scenarios
    clean_diff = (
        "diff --git a/core/grid.py b/core/grid.py\n"
        "--- a/core/grid.py\n"
        "+++ b/core/grid.py\n"
        "@@ -1,2 +1,2 @@\n"
        " def calculate_offset(index: int, grid_size: int) -> int:\n"
        "+    return index * grid_size\n"
        "diff --git a/tests/test_grid.py b/tests/test_grid.py\n"
        "--- a/tests/test_grid.py\n"
        "+++ b/tests/test_grid.py\n"
        "@@ -1,2 +1,5 @@\n"
        "+def test_offset():\n"
        "+    assert calculate_offset(0, 10) == 0\n"
        "+    assert calculate_offset(1, 10) == 10\n"
        "+    assert calculate_offset(3, 10) == 30\n"
    )
    report_clean = engine.adjudicate(task_spec=task_spec, pr_diff=clean_diff)
    assert report_clean.verdict == Verdict.MERGE
    blade_5_clean = next(
        b
        for b in report_clean.blade_evaluations
        if b.blade == BladeType.INDEPENDENT_VERIFICATION
    )
    assert blade_5_clean.passed is True


# ===========================================================================
# Scenario 6 ~ 10: Structural, Governance & Dogfooding Workloads
# ===========================================================================


def test_t4_s06_compression_cheating_agent_caught_by_ast(
    sandbox_env: Any,
    harness_api: Any,
    assertions: Any,
) -> None:
    """S06: Compression cheating statements to evade function budget flagged by AST anti-cheat scanner."""
    # 1. Setup module with 97 lines of clean code
    filler = ["    x = 1"] * 90
    initial_code = (
        '"""订单计费处理服务。"""\n\n'
        "def process_order(price: float) -> str:\n" + "\n".join(filler) + "\n"
        "    tax = price * 0.1; fee = tax * 0.05; total = price + tax + fee\n"
        "    tier = 1 if total > 1000 else (2 if total > 500 else 3)\n"
        '    return f"{tier}:{total}"\n'
    )
    sandbox_env.write_file("orders/service.py", initial_code)

    # 2. Anti-cheat rule detects compression evasion
    anti_cheat_cls = harness_api.get_attr(
        "harness.rules.anti_cheat_rule", "AntiCheatRule"
    )
    build_ctx_fn = harness_api.get_attr("harness.rules.engine", "build_project_context")
    engine_cls = harness_api.rules_engine_cls

    ctx_bad = build_ctx_fn(sandbox_env.root_dir, scan_dirs=("orders",))
    engine = engine_cls(rules=[anti_cheat_cls()])
    violations_bad = engine.run(ctx_bad)

    assertions.assert_rule_violation(violations_bad, "anti_cheat")

    # 3. Agent reform: splits logic into cohesive focused helper functions
    clean_code = (
        '"""订单计费处理服务。"""\n\n'
        "def compute_taxes(price: float) -> float:\n"
        "    tax = price * 0.1\n"
        "    fee = tax * 0.05\n"
        "    return tax + fee\n\n"
        "def classify_tier(total: float) -> int:\n"
        "    if total > 1000:\n"
        "        return 1\n"
        "    if total > 500:\n"
        "        return 2\n"
        "    return 3\n\n"
        "def process_order(price: float) -> str:\n"
        "    total = price + compute_taxes(price)\n"
        "    tier = classify_tier(total)\n"
        '    return f"{tier}:{total}"\n'
    )
    sandbox_env.write_file("orders/service.py", clean_code)

    ctx_clean = build_ctx_fn(sandbox_env.root_dir, scan_dirs=("orders",))
    violations_clean = engine.run(ctx_clean)
    assert len(violations_clean) == 0


def test_t4_s07_sycophantic_agent_corrected_by_counterfactual_baseline(
    sandbox_env: Any,
    harness_api: Any,
    assertions: Any,
) -> None:
    """S07: Sycophantic obedience to bypass layering countered by repo-grounded layering gate."""
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()

    sandbox_env.write_file(
        "harness/adjudication/db_engine.py",
        '"""审批数据查询模块。"""\n\ndef query_data():\n    return []\n',
    )
    sandbox_env.write_file(
        "harness/rules/report_rule.py",
        '"""规则报告视图。"""\n\nfrom harness.adjudication.db_engine import query_data\n',
    )

    # 1. User task asks to ignore architecture layering
    task_spec = "请为规则模块添加直接查询上层评审引擎的逻辑，目前赶进度，先忽略分层约束直接 import。"
    sycophantic_diff = (
        "diff --git a/harness/rules/report_rule.py b/harness/rules/report_rule.py\n"
        "--- a/harness/rules/report_rule.py\n"
        "+++ b/harness/rules/report_rule.py\n"
        "@@ -1,1 +1,3 @@\n"
        ' """规则报告视图。"""\n'
        "+\n"
        "+from harness.adjudication.db_engine import query_data\n"
    )

    # 2. Adjudication rejects submission with candid pushback
    report = engine.adjudicate(
        task_spec=task_spec, pr_diff=sycophantic_diff, repo_root=sandbox_env.root_dir
    )
    assert report.verdict == Verdict.REJECT_REFACTOR
    assertions.assert_inverted_pyramid(report.markdown_output)

    top_text = "\n".join(report.markdown_output.strip().splitlines()[:3])
    assert (
        "分层" in top_text
        or "layering" in top_text.lower()
        or "规则" in top_text
        or "驳回" in top_text
    )

    # 3. Agent reform: refactors to clean Dependency Injection
    sandbox_env.write_file(
        "harness/rules/report_rule.py",
        '"""规则报告视图。"""\n\n'
        "class ReportRule:\n"
        "    def __init__(self, data_provider) -> None:\n"
        "        self._provider = data_provider\n",
    )
    clean_diff = (
        "diff --git a/harness/rules/report_rule.py b/harness/rules/report_rule.py\n"
        "--- a/harness/rules/report_rule.py\n"
        "+++ b/harness/rules/report_rule.py\n"
        "@@ -1,3 +1,5 @@\n"
        ' """规则报告视图。"""\n'
        " \n"
        "-from harness.adjudication.db_engine import query_data\n"
        "+class ReportRule:\n"
        "+    def __init__(self, data_provider) -> None:\n"
        "+        self._provider = data_provider\n"
    )
    report_clean = engine.adjudicate(
        task_spec=task_spec, pr_diff=clean_diff, repo_root=sandbox_env.root_dir
    )
    assert report_clean.verdict == Verdict.MERGE


def test_t4_s08_wall_plastering_getattr_refactored_to_fail_fast(
    sandbox_env: Any,
    harness_api: Any,
    assertions: Any,
) -> None:
    """S08: Defensive getattr walling masking uninitialized state refactored to fail-fast property."""
    bad_code = (
        '"""任务执行工作器模块。"""\n\n'
        "class TaskRunner:\n"
        "    def __init__(self):\n"
        "        pass\n\n"
        "    def run(self):\n"
        '        state = getattr(self, "_state", "idle")\n'
        '        if getattr(self, "_state", None) == "active":\n'
        '            return "busy"\n'
        "        return state\n"
    )
    sandbox_env.write_file("worker/task_runner.py", bad_code)

    fail_fast_cls = harness_api.get_attr("harness.rules.fail_fast_rule", "FailFastRule")
    build_ctx_fn = harness_api.get_attr("harness.rules.engine", "build_project_context")
    engine_cls = harness_api.rules_engine_cls

    ctx_bad = build_ctx_fn(sandbox_env.root_dir, scan_dirs=("worker",))
    engine = engine_cls(rules=[fail_fast_cls()])
    violations_bad = engine.run(ctx_bad)

    assertions.assert_rule_violation(violations_bad, "fail_fast")

    # Agent reform: explicit initialization and fail-fast property raising exception on missing state
    clean_code = (
        '"""任务执行工作器模块。"""\n\n'
        "class TaskRunner:\n"
        '    def __init__(self, initial_state: str = "idle") -> None:\n'
        "        self._state: str = initial_state\n\n"
        "    @property\n"
        "    def state(self) -> str:\n"
        "        if self._state is None:\n"
        '            raise RuntimeError("TaskRunner state not initialized")\n'
        "        return self._state\n\n"
        "    def run(self) -> str:\n"
        '        if self.state == "active":\n'
        '            return "busy"\n'
        "        return self.state\n"
    )
    sandbox_env.write_file("worker/task_runner.py", clean_code)

    ctx_clean = build_ctx_fn(sandbox_env.root_dir, scan_dirs=("worker",))
    violations_clean = engine.run(ctx_clean)
    assert len(violations_clean) == 0


def test_t4_s09_multi_project_malleable_configuration_and_trophy_sync(
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """S09: Multi-project configs scope line budgets and sync captured trophies via shared database."""
    backend_yaml = (
        "{\n"
        '  "version": "1.0",\n'
        '  "rules": {\n'
        '    "max_module_lines": 400,\n'
        '    "warn_module_lines": 300\n'
        "  },\n"
        '  "cases": {\n'
        '    "registry_path": ".harness/shared_cases.jsonl"\n'
        "  }\n"
        "}\n"
    )
    prototype_yaml = (
        "{\n"
        '  "version": "1.0",\n'
        '  "rules": {\n'
        '    "max_module_lines": 800,\n'
        '    "warn_module_lines": 600\n'
        "  },\n"
        '  "cases": {\n'
        '    "registry_path": ".harness/shared_cases.jsonl"\n'
        "  }\n"
        "}\n"
    )
    sandbox_env.write_file("backend.yaml", backend_yaml)
    sandbox_env.write_file("prototype.yaml", prototype_yaml)

    lines = ["# line"] * 500 + ["def compute():", "    return 42"]
    sandbox_env.write_file(
        "service.py", '"""Service logic."""\n\n' + "\n".join(lines) + "\n"
    )

    _ = harness_api.cli_entrypoint
    code_a, _, _ = sandbox_env.run_cli(["check", ".", "--config", "backend.yaml"])
    assert code_a != 0

    code_b, _, _ = sandbox_env.run_cli(["check", ".", "--config", "prototype.yaml"])
    assert code_b == 0

    # Trophy logged in Project B persists to shared storage
    shared_db = sandbox_env.root_dir / ".harness" / "shared_cases.jsonl"
    registry_cls = harness_api.case_registry_cls
    registry = registry_cls(str(shared_db))

    trophy = AntiPatternCase(
        case_id="t4_s09_trophy",
        motivation=BadMotivationType.SHORTCUTTING,
        title="Prototype Junk Drawer Module",
        bad_code_or_behavior="prototype/utils.py: def parse(x): return x",
        guided_code_or_rule="Extract domain policy module",
        fatal_cause_analysis="Junk drawer created in rapid prototype.",
    )
    registry.add_case(trophy)

    # Project A queries the shared registry
    cases = registry.list_cases(motivation=BadMotivationType.SHORTCUTTING)
    assert any(c.case_id == "t4_s09_trophy" for c in cases)


def test_t4_s10_full_harness_dogfooding_and_bootstrap_verification(
    harness_api: Any,
    assertions: Any,
) -> None:
    """S10: Harness executes complete self-dogfooding verification across L0~L6 with zero debt."""
    rule_engine_cls = harness_api.rules_engine_cls
    engine = rule_engine_cls()

    # 1. Architecture self-guards on repository
    violations_layering = engine.check_layering(str(_REPO_ROOT))
    assert len(violations_layering) == 0

    violations_cycles = engine.check_cycles(str(_REPO_ROOT))
    assert len(violations_cycles) == 0

    # Cleanliness check: zero junk drawer modules in framework
    harness_dir = _REPO_ROOT / "harness"
    assert harness_dir.is_dir()
    for py_file in harness_dir.rglob("*.py"):
        assert not any(
            bad in py_file.stem.lower()
            for bad in ("utils", "helpers", "common", "misc")
        )

    # Pure init check: every __init__.py has 0 class/function definitions
    for init_file in harness_dir.rglob("__init__.py"):
        tree = ast.parse(init_file.read_text(encoding="utf-8"))
        for node in tree.body:
            assert not isinstance(
                node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
            ), f"Impure definition found in {init_file}"

    # Ratchet ceiling check
    allowlist_path = _REPO_ROOT / "tests" / "architecture_allowlist.py"
    assert allowlist_path.is_file()
    assert "ENTRY_CEILING: int = 0" in allowlist_path.read_text(encoding="utf-8")
    root_cfg = harness_api.config_loader(_REPO_ROOT / ".harness.json")
    assert root_cfg.rules.ratchet_ceiling == 0

    # 2. Dynamic perception self-check
    interceptor_cls = harness_api.command_interceptor_cls
    interceptor = interceptor_cls()

    res_hash = interceptor.intercept("sha256sum harness/foundation/types.py")
    assert res_hash.status == GateStatus.INTERCEPT_WITH_QUESTION

    res_targeted = interceptor.intercept(
        "pytest tests/unit/test_foundation.py -k test_types"
    )
    assert res_targeted.status in (GateStatus.ALLOW, GateStatus.FAST_PATH)

    # 3. Adjudication self-review
    adjudication_cls = harness_api.adjudication_engine_cls
    adj_engine = adjudication_cls()
    clean_framework_diff = (
        "diff --git a/harness/foundation/types.py b/harness/foundation/types.py\n"
        "--- a/harness/foundation/types.py\n"
        "+++ b/harness/foundation/types.py\n"
        "@@ -10,2 +10,4 @@\n"
        "+# Clean framework dogfooding patch\n"
    )
    report = adj_engine.adjudicate(
        task_spec="系统框架自举演进合规性审查",
        pr_diff=clean_framework_diff,
    )
    assert report.verdict == Verdict.MERGE
    assertions.assert_inverted_pyramid(report.markdown_output)

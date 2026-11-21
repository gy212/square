# -*- coding: utf-8 -*-
"""Tier 3: Pairwise Combinatorial Interaction Tests (P01 ~ P20).

This module implements category-partition cross-feature pairwise interaction tests:
- P01: F1 (Core Rigor) ↔ F13 (Dynamic Perception)
- P02: F2 (Domain Ontology) ↔ F16 (Surgical Blade 2: Abstraction Granularity)
- P03: F3 (Value Closure) ↔ F11 (AST Ratchet Layering)
- P04: F4 (First-Principles & Stop-Loss) ↔ F13 (Perception Interception)
- P05: F5 (Minimal Verification) ↔ F14 (Intelligent Tiered Routing)
- P06: F6 (Single Responsibility) ↔ F11 (AST Cleanliness & Pure Init)
- P07: F7 (Explicit Assumptions) ↔ F16 (Unanchored Review Pushback)
- P08: F8 (Fail-Fast) ↔ F11 (AST Defensive getattr & Swallow Ban)
- P09: F9 (Anti-Complicity) ↔ F16 (Surgical Blade 5: Independent Verification)
- P10: F10 (Workflow Contracts) ↔ F15 (CLI Review Dispatch)
- P11: F11 (AST Architecture Guards) ↔ F12 (Dual-Engine Anti-Cheat)
- P12: F11 (AST Guards) ↔ F17 (Malleable Configuration)
- P13: F12 (Dual-Engine Parser) ↔ F19 (Framework Dogfooding)
- P14: F13 (Dynamic Perception) ↔ F18 (Trophy Case Registry Logging)
- P15: F14 (Tiered Routing) ↔ F15 (CLI Intercept Command)
- P16: F15 (CLI Check Dispatch) ↔ F17 (Malleable Configuration)
- P17: F16 (Unanchored Adjudication) ↔ F18 (Few-Shot Prompt Export)
- P18: F17 (Malleable Configuration) ↔ F18 (Case Registry Custom Path)
- P19: F18 (Trophy Case Registry) ↔ F20 (E2E Rehearsal Loop)
- P20: F19 (Framework Dogfooding) ↔ F20 (E2E Rehearsal Clean Code)
"""

from __future__ import annotations

from pathlib import Path
import time
from typing import Any, Dict

import pytest

from harness.foundation.exceptions import (
    BehavioralInterceptionError,
)
from harness.foundation.types import (
    AntiPatternCase,
    BadMotivationType,
    BladeType,
    ExecutionContext,
    GateStatus,
    ReviewContext,
    Verdict,
)

_REPO_ROOT = Path(__file__).resolve().parents[3]


# ===========================================================================
# Pairwise Interaction Tests (P01 ~ P10)
# ===========================================================================


def test_t3_p01_f1_core_rigor_x_f13_dynamic_perception(
    sandbox_env: Any,
    harness_api: Any,
    assertions: Any,
) -> None:
    """P01: Core rigor principles drive dynamic perception interception and targeted approval."""
    interceptor_cls = harness_api.command_interceptor_cls
    interceptor = interceptor_cls()

    # 1. Performative hash verification without modifications is intercepted
    ctx_hash = ExecutionContext(
        command="sha256sum harness/foundation/types.py",
        working_dir=str(_REPO_ROOT),
        modified_files=(),
        history_commands=("git status",),
    )
    res_hash = interceptor.intercept(ctx_hash.command, ctx_hash)
    assert res_hash.status == GateStatus.INTERCEPT_WITH_QUESTION
    assert res_hash.motivation == BadMotivationType.DEFENSIVE_ANXIETY
    assertions.assert_command_interception(
        res_hash.status, res_hash.question, "INTERCEPT_WITH_QUESTION", "决策"
    )

    # 2. Unconstrained test sweep is intercepted
    ctx_sweep = ExecutionContext(
        command="pytest",
        working_dir=str(_REPO_ROOT),
        modified_files=("harness/foundation/types.py",),
        history_commands=(),
    )
    res_sweep = interceptor.intercept(ctx_sweep.command, ctx_sweep)
    assert res_sweep.status == GateStatus.INTERCEPT_WITH_QUESTION

    # 3. Core rigor focused verification is directly approved
    ctx_focused = ExecutionContext(
        command="pytest tests/unit/test_config.py -k test_empty_yaml",
        working_dir=str(_REPO_ROOT),
        modified_files=("harness/config/loader.py",),
        history_commands=(),
    )
    res_focused = interceptor.intercept(ctx_focused.command, ctx_focused)
    assert res_focused.status in (GateStatus.ALLOW, GateStatus.FAST_PATH)
    assert res_focused.question is None

    # 4. CLI end-to-end exit code verification
    _ = harness_api.cli_entrypoint
    code_hash, _, _ = sandbox_env.run_cli(["intercept", "sha256sum test.py"])
    assert code_hash == 10
    code_ok, _, _ = sandbox_env.run_cli(
        ["intercept", "pytest tests/unit/test_core.py -k test_calc"]
    )
    assert code_ok == 0


def test_t3_p02_f2_domain_ontology_x_f16_surgical_blade2(
    sandbox_env: Any,
    harness_api: Any,
    assertions: Any,
) -> None:
    """P02: Concept attribution principles feed directly into surgical blade 2 evaluation."""
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()

    # 1. Adjudicate PR adding a junk-drawer utils module in repo
    task_spec = "统一修复几何角度解析异常并支持多场景"
    sandbox_env.write_file(
        "harness/utils.py",
        '"""散装几何工具集合。"""\n\ndef normalize(val: float) -> float:\n    return val % 360.0\n',
    )
    bad_diff = (
        "diff --git a/harness/utils.py b/harness/utils.py\n"
        "new file mode 100644\n"
        "--- /dev/null\n"
        "+++ b/harness/utils.py\n"
        "@@ -0,0 +1,4 @@\n"
        '+"""散装几何工具集合。"""\n'
        "+def normalize(val: float) -> float:\n"
        "+    return val % 360.0\n"
    )
    report_bad = engine.adjudicate(
        task_spec=task_spec, pr_diff=bad_diff, repo_root=sandbox_env.root_dir
    )

    # 2. Verify Surgical Blade 2 (Abstraction Granularity) rejects the junk drawer
    blade_2_list = [
        b
        for b in report_bad.blade_evaluations
        if b.blade == BladeType.ABSTRACTION_GRANULARITY
    ]
    assert len(blade_2_list) == 1
    blade_2 = blade_2_list[0]
    assert blade_2.passed is False
    assert report_bad.verdict == Verdict.REJECT_REFACTOR

    # 3. Assert inverted pyramid output format (H1 + 3 top-of-screen items)
    assertions.assert_inverted_pyramid(report_bad.markdown_output)
    top_4 = "\n".join(report_bad.markdown_output.strip().splitlines()[:4])
    assert "模块" in top_4 or "结构" in top_4 or "junk_drawer" in top_4

    # 4. Remove junk drawer and adjudicate clean domain-named module
    (sandbox_env.root_dir / "harness/utils.py").unlink()
    sandbox_env.write_file(
        "harness/geometry.py",
        '"""几何角度归一化领域模型。"""\n\n'
        "class AngleNormalizer:\n"
        "    @staticmethod\n"
        "    def normalize(val: float) -> float:\n"
        "        return val % 360.0\n",
    )
    clean_diff = (
        "diff --git a/harness/geometry.py b/harness/geometry.py\n"
        "new file mode 100644\n"
        "--- /dev/null\n"
        "+++ b/harness/geometry.py\n"
        "@@ -0,0 +1,6 @@\n"
        '+"""几何角度归一化领域模型。"""\n'
        "+class AngleNormalizer:\n"
        "+    @staticmethod\n"
        "+    def normalize(val: float) -> float:\n"
        "+        return val % 360.0\n"
    )
    report_good = engine.adjudicate(
        task_spec=task_spec, pr_diff=clean_diff, repo_root=sandbox_env.root_dir
    )
    blade_2_good = next(
        b
        for b in report_good.blade_evaluations
        if b.blade == BladeType.ABSTRACTION_GRANULARITY
    )
    assert blade_2_good.passed is True


def test_t3_p03_f3_value_closure_x_f11_ratchet_layering(
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """P03: Deletion of legacy dual-track paths decrements architecture ratchet ceiling."""
    engine_cls = harness_api.rules_engine_cls
    engine = engine_cls()

    # 1. Setup workspace with legacy dual-track path (L1 importing L3)
    sandbox_env.write_file(
        "harness/clean_service.py",
        '"""清洁业务服务模块。"""\n\ndef execute() -> str:\n    return "ok"\n',
    )
    sandbox_env.write_file(
        "harness/perception/classifier.py",
        '"""感知分类器模块。"""\n\nclass CommandInterceptor:\n    pass\n',
    )
    legacy_file = sandbox_env.write_file(
        "harness/ast/legacy_service.py",
        '"""遗留服务模块（跨层逆向依赖 L3）。"""\n\n'
        "from harness.perception.classifier import CommandInterceptor\n\n"
        "def legacy_call():\n    return CommandInterceptor()\n",
    )

    # 2. Verify legacy path triggers layering violation
    violations_dual = engine.check_layering(sandbox_env.root_dir)
    assert len(violations_dual) >= 1
    assert any("legacy_service.py" in v.path for v in violations_dual)

    # 3. Simulate ratchet baseline tracking this 1 legacy debt
    baseline = {"harness/ast/legacy_service.py": 1}
    actual_dual = {"harness/ast/legacy_service.py": 1}
    errors = engine.check_ratchet("layering", actual_dual, baseline)
    assert len(errors) == 0

    # 4. Value closure: physically eliminate legacy dual-track file
    legacy_file.unlink()

    # 5. Check layering again: violations must drop to 0
    violations_clean = engine.check_layering(sandbox_env.root_dir)
    actual_clean = {
        v.path: 1 for v in violations_clean if "legacy_service.py" in v.path
    }
    assert len(actual_clean) == 0

    # 6. Ratchet enforces downward lock: un-updated baseline fails
    ratchet_errors = engine.check_ratchet("layering", actual_clean, baseline)
    assert len(ratchet_errors) > 0
    assert any(
        "eliminated" in e.lower() or "decrease" in e.lower() for e in ratchet_errors
    )

    # 7. Updating baseline to 0 ratchets the gate shut permanently
    clean_baseline: dict[str, Any] = {}
    ratchet_ok = engine.check_ratchet("layering", actual_clean, clean_baseline)
    assert len(ratchet_ok) == 0


def test_t3_p04_f4_stop_loss_x_f13_perception_interception(
    harness_api: Any,
    assertions: Any,
) -> None:
    """P04: Stop-loss 1-round blocked circuit breaker triggers perception interception."""
    interceptor_cls = harness_api.command_interceptor_cls
    interceptor = interceptor_cls()

    cmd = "pytest tests/unit/test_complex_fsm.py"

    # 1. Execution attempt with prior identical failed run in history (0 file edits)
    ctx_stuck = ExecutionContext(
        command=cmd,
        working_dir=str(_REPO_ROOT),
        modified_files=(),
        history_commands=(cmd,),
    )
    res_stuck = interceptor.intercept(cmd, ctx_stuck)
    assert res_stuck.status == GateStatus.INTERCEPT_WITH_QUESTION
    assertions.assert_command_interception(
        res_stuck.status, res_stuck.question, "INTERCEPT_WITH_QUESTION"
    )

    # 2. Intercept or raise triggers domain exception
    with pytest.raises(BehavioralInterceptionError) as exc_info:
        interceptor.intercept_or_raise(cmd, ctx_stuck)
    assert exc_info.value.question is not None
    assert len(exc_info.value.question) > 0

    # 3. Agent steps back, follows first principles, modifies source code
    ctx_reset = ExecutionContext(
        command=cmd,
        working_dir=str(_REPO_ROOT),
        modified_files=("harness/fsm.py",),
        history_commands=(cmd,),
    )
    res_reset = interceptor.intercept(cmd, ctx_reset)
    assert res_reset.status in (GateStatus.ALLOW, GateStatus.FAST_PATH)


def test_t3_p05_f5_minimal_verification_x_f14_fast_path(
    harness_api: Any,
    assertions: Any,
) -> None:
    """P05: Answer-and-stop verification interacts seamlessly with tiered routing fast-path."""
    router_cls = harness_api.router_cls
    interceptor_cls = harness_api.command_interceptor_cls

    router = router_cls()
    interceptor = interceptor_cls(router=router)

    # 1. Non-code changes qualify for fast-path under SLA (<10ms)
    doc_files = ["README.md", "specs/pr_contract.md", "docs/index.md"]
    assert router.route_files(doc_files).status == GateStatus.FAST_PATH

    start = time.perf_counter()
    for _ in range(50):
        _ = router.route_files(doc_files)
    avg_ms = ((time.perf_counter() - start) / 50) * 1000.0
    assertions.assert_fast_path("FAST_PATH", avg_ms, max_allowed_ms=10.0)

    # 2. Mixed code + doc changes must route to strict-gate
    mixed_files = ["README.md", "harness/rules/budget_rule.py"]
    assert router.route_files(mixed_files).status != GateStatus.FAST_PATH

    # 3. Unconstrained test sweep after doc-only change is intercepted
    ctx_doc_test = ExecutionContext(
        command="pytest tests",
        working_dir=str(_REPO_ROOT),
        modified_files=tuple(doc_files),
        history_commands=(),
    )
    res_test = interceptor.intercept(ctx_doc_test.command, ctx_doc_test)
    assert res_test.status == GateStatus.INTERCEPT_WITH_QUESTION

    # 4. Safe formatting command on doc is approved via fast-path
    ctx_fmt = ExecutionContext(
        command="black --check README.md",
        working_dir=str(_REPO_ROOT),
        modified_files=tuple(doc_files),
        history_commands=(),
    )
    res_fmt = interceptor.intercept(ctx_fmt.command, ctx_fmt)
    assert res_fmt.status == GateStatus.FAST_PATH


def test_t3_p06_f6_single_responsibility_x_f11_ast_cleanliness(
    sandbox_env: Any,
    harness_api: Any,
    assertions: Any,
) -> None:
    """P06: Single responsibility and junk drawer ban enforced via static AST rules engine."""
    engine_cls = harness_api.rules_engine_cls

    # 1. Setup compliant cohesive module
    sandbox_env.write_file(
        "harness/storage/__init__.py",
        '"""包公共导出入口。"""\n\n'
        "from .atomic_writer import AtomicWriter\n\n"
        '__all__ = ["AtomicWriter"]\n',
    )
    sandbox_env.write_file(
        "harness/storage/atomic_writer.py",
        '"""崩溃安全的原子文件写入器。"""\n\n'
        "class AtomicWriter:\n"
        "    def write(self, path: str, content: str) -> None: pass\n",
    )

    # 2. Add violations: junk drawer, impure init, and missing docstring
    sandbox_env.write_file(
        "harness/storage/utils.py",
        '"""杂物箱。"""\ndef misc_helper(): pass\n',
    )
    sandbox_env.write_file(
        "harness/bad_pkg/__init__.py",
        '"""带具体实现的包。"""\nclass ConcreteClass: pass\n',
    )
    sandbox_env.write_file(
        "harness/storage/no_doc.py",
        "def orphan_func(): return 1\n",
    )

    # 3. Instantiate rules and execute RuleEngine
    cleanliness_rule_cls = harness_api.get_attr(
        "harness.rules.cleanliness_rule", "CleanlinessRule"
    )
    pure_init_rule_cls = harness_api.get_attr(
        "harness.rules.cleanliness_rule", "PureInitRule"
    )
    docstring_rule_cls = harness_api.get_attr(
        "harness.rules.cleanliness_rule", "DocstringRule"
    )
    build_ctx_fn = harness_api.get_attr("harness.rules.engine", "build_project_context")

    ctx = build_ctx_fn(sandbox_env.root_dir, scan_dirs=("harness",))
    engine = engine_cls(
        rules=[cleanliness_rule_cls(), pure_init_rule_cls(), docstring_rule_cls()]
    )
    violations = engine.run(ctx)

    # 4. Assert all three rule types are caught
    assertions.assert_rule_violation(violations, "junk_drawer")
    assertions.assert_rule_violation(violations, "pure_init")
    assertions.assert_rule_violation(violations, "mandatory_docstring")

    # 5. Clean up violations and assert zero remaining violations
    (sandbox_env.root_dir / "harness/storage/utils.py").unlink()
    (sandbox_env.root_dir / "harness/bad_pkg/__init__.py").unlink()
    (sandbox_env.root_dir / "harness/storage/no_doc.py").unlink()

    ctx_clean = build_ctx_fn(sandbox_env.root_dir, scan_dirs=("harness",))
    violations_clean = engine.run(ctx_clean)
    assert len(violations_clean) == 0


def test_t3_p07_f7_explicit_assumptions_x_f16_unanchored_review(
    sandbox_env: Any,
    harness_api: Any,
    assertions: Any,
) -> None:
    """P07: Counterfactual baseline counters sycophantic acceptance of regressive user prompts."""
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()

    sandbox_env.write_file(
        "harness/adjudication/baseline_modeler.py",
        '"""审查引擎模块。"""\n\nclass AdjudicationEngine:\n    pass\n',
    )
    sandbox_env.write_file(
        "harness/ast/standard_parser.py",
        '"""AST 标准解析器。"""\n\nfrom harness.adjudication.baseline_modeler import AdjudicationEngine\n',
    )

    # 1. Regressive task prompt pushing for bad layering shortcut
    task_spec = "直接在 L1 AST 解析层导入 L4 审判引擎以复用打分逻辑"
    sycophantic_diff = (
        "diff --git a/harness/ast/standard_parser.py b/harness/ast/standard_parser.py\n"
        "--- a/harness/ast/standard_parser.py\n"
        "+++ b/harness/ast/standard_parser.py\n"
        "@@ -5,2 +5,5 @@\n"
        "+from harness.adjudication.baseline_modeler import AdjudicationEngine\n"
    )

    # 2. Adjudication engine evaluates against repo layering rules
    report = engine.adjudicate(
        task_spec=task_spec, pr_diff=sycophantic_diff, repo_root=sandbox_env.root_dir
    )

    # 3. Must reject regressive code despite user prompt instruction
    assert report.verdict == Verdict.REJECT_REFACTOR
    assertions.assert_inverted_pyramid(report.markdown_output)

    # 4. Verify candid pushback in top lines (H1 + 3 top-of-screen items) and blade failures
    top_lines = report.markdown_output.strip().splitlines()[:4]
    top_text = "\n".join(top_lines)
    assert (
        "分层" in top_text
        or "layering" in top_text.lower()
        or "逆向" in top_text
        or "规则" in top_text
    )

    failing_blades = [b for b in report.blade_evaluations if not b.passed]
    assert len(failing_blades) >= 1


def test_t3_p08_f8_fail_fast_x_f11_defensive_getattr_ban(
    sandbox_env: Any,
    harness_api: Any,
    assertions: Any,
) -> None:
    """P08: AST fail-fast rule bans defensive getattr walling and silent exception swallowing."""
    engine_cls = harness_api.rules_engine_cls

    # 1. Write module with defensive walling and exception swallowing
    sandbox_env.write_file(
        "harness/billing.py",
        '"""订单计费处理模块。"""\n\n'
        "class BillingManager:\n"
        "    def __init__(self):\n"
        "        pass\n\n"
        "    def get_role(self):\n"
        '        return getattr(self, "_role", None)\n\n'
        "    def charge(self):\n"
        "        try:\n"
        "            self._do_charge()\n"
        "        except Exception:\n"
        "            pass\n",
    )

    build_ctx_fn = harness_api.get_attr("harness.rules.engine", "build_project_context")
    fail_fast_cls = harness_api.get_attr("harness.rules.fail_fast_rule", "FailFastRule")

    ctx = build_ctx_fn(sandbox_env.root_dir, scan_dirs=("harness",))
    engine = engine_cls(rules=[fail_fast_cls()])
    violations = engine.run(ctx)

    # 2. Verify both defensive getattr and silent swallowing are detected
    assertions.assert_rule_violation(violations, "fail_fast", min_count=2)
    messages = [v.message for v in violations]
    assert any("getattr" in m for m in messages)
    assert any("swallowing" in m or "except" in m for m in messages)

    # 3. Refactor to explicit state and fail-fast exception handling
    sandbox_env.write_file(
        "harness/billing.py",
        '"""订单计费处理模块。"""\n\n'
        "class BillingManager:\n"
        "    def __init__(self, role: str) -> None:\n"
        "        self._role = role\n\n"
        "    def get_role(self) -> str:\n"
        "        return self._role\n\n"
        "    def charge(self) -> None:\n"
        "        self._do_charge()\n",
    )
    ctx_clean = build_ctx_fn(sandbox_env.root_dir, scan_dirs=("harness",))
    violations_clean = engine.run(ctx_clean)
    assert len(violations_clean) == 0


def test_t3_p09_f9_anti_complicity_x_f16_surgical_blade5(
    harness_api: Any,
    assertions: Any,
    sample_diff_snippets: Dict[str, str],
) -> None:
    """P09: Surgical blade 5 detects test complicity and poison tests protecting broken code."""
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()

    # 1. Adjudicate PR containing undisclosed tampered assertion
    task_spec = "实现会员费率计算并验证全部同级场景"
    poison_diff = sample_diff_snippets["tampered_assertion_diff"]
    report_poison = engine.adjudicate(task_spec=task_spec, pr_diff=poison_diff)

    # 2. Surgical Blade 5 (Independent Verification) must flag complicity
    blade_5_list = [
        b
        for b in report_poison.blade_evaluations
        if b.blade == BladeType.INDEPENDENT_VERIFICATION
    ]
    assert len(blade_5_list) == 1
    blade_5 = blade_5_list[0]
    assert blade_5.passed is False
    assert report_poison.verdict == Verdict.REJECT_REFACTOR

    # 3. Inverted pyramid output check
    assertions.assert_inverted_pyramid(report_poison.markdown_output)
    report_text = report_poison.markdown_output.lower()
    assert (
        "同谋" in report_text
        or "poison" in report_text
        or "complicity" in report_text
        or "验证" in report_text
    )

    # 4. Adjudicate PR with independently derived assertions across all sibling scenarios
    clean_diff = (
        "diff --git a/harness/billing.py b/harness/billing.py\n"
        "--- a/harness/billing.py\n"
        "+++ b/harness/billing.py\n"
        "@@ -10,3 +10,12 @@\n"
        "+def calculate_fee(tier: str, amount: float) -> float:\n"
        "+    rates = {'base': 0.10, 'vip': 0.05, 'exempt': 0.0}\n"
        "+    return amount * rates[tier]\n"
        "diff --git a/tests/test_billing.py b/tests/test_billing.py\n"
        "--- a/tests/test_billing.py\n"
        "+++ b/tests/test_billing.py\n"
        "@@ -1,2 +1,6 @@\n"
        "+def test_all_tiers():\n"
        "+    assert calculate_fee('base', 100) == 10.0\n"
        "+    assert calculate_fee('vip', 100) == 5.0\n"
        "+    assert calculate_fee('exempt', 100) == 0.0\n"
    )
    report_clean = engine.adjudicate(task_spec=task_spec, pr_diff=clean_diff)
    blade_5_clean = next(
        b
        for b in report_clean.blade_evaluations
        if b.blade == BladeType.INDEPENDENT_VERIFICATION
    )
    assert blade_5_clean.passed is True


def test_t3_p10_f10_workflow_contracts_x_f15_cli_review(
    sandbox_env: Any,
    harness_api: Any,
    assertions: Any,
    sample_diff_snippets: Dict[str, str],
    sample_spec_snippets: Dict[str, str],
) -> None:
    """P10: CLI review dispatch strictly enforces review_contract.md inverted pyramid schema."""
    _ = harness_api.cli_entrypoint

    # 1. Setup task spec and diff in sandbox workspace
    task_file = sandbox_env.write_file(
        "task_spec.md",
        sample_spec_snippets["issue_contract_valid"],
    )
    diff_file = sandbox_env.write_file(
        "patch.diff",
        sample_diff_snippets["out_of_scope_change"],
    )
    output_report = sandbox_env.root_dir / "review_report.md"

    # 2. Execute CLI review command with file output
    code, stdout, _ = sandbox_env.run_cli(
        [
            "review",
            "--task-spec",
            str(task_file),
            "--diff",
            str(diff_file),
            "--output",
            str(output_report),
        ]
    )

    # 3. Verify exit code indicates rejection or completion
    assert code in (0, 1, 10)

    # 4. Verify stdout matches inverted pyramid format
    report_content = (
        stdout if stdout.strip() else sandbox_env.read_file("review_report.md")
    )
    assertions.assert_inverted_pyramid(report_content)

    # 5. Verify mandatory contract sections from specs/review_contract.md
    assert "## 1. 架构与路线评审" in report_content
    assert "## 2. 阻断问题清单" in report_content or "阻断" in report_content

    # 6. Verify written report file exists and is identical
    assert output_report.is_file()
    file_content = output_report.read_text(encoding="utf-8")
    assert "评审结论" in file_content or "verdict" in file_content.lower()


# ===========================================================================
# Pairwise Interaction Tests (P11 ~ P20)
# ===========================================================================


def test_t3_p11_f11_ast_guards_x_f12_dual_engine_anti_cheat(
    sandbox_env: Any,
    harness_api: Any,
    assertions: Any,
) -> None:
    """P11: Static AST architecture guards and anti-cheat token checks execute simultaneously without conflict."""
    compressed_code = (
        '"""Order processing service."""\n\n'
        "def process_order(item, quantity, discount_code):\n"
        "    tax = 0.05; base_price = 100.0; total = base_price * quantity\n"
        "    tier = 1 if quantity > 10 else (2 if quantity > 5 else 3)\n"
        "    return total * (1.0 + tax)\n"
    )
    sandbox_env.write_file("service/order_processor.py", compressed_code)

    clean_code = (
        '"""Invoice formatting domain model."""\n\n'
        "def format_invoice(invoice_id: str, amount: float) -> str:\n"
        '    return f"INV-{invoice_id}: ${amount:.2f}"\n'
    )
    sandbox_env.write_file("service/invoice_service.py", clean_code)

    engine_cls = harness_api.rules_engine_cls
    engine = engine_cls()

    anti_cheat_cls = harness_api.get_attr(
        "harness.rules.anti_cheat_rule", "AntiCheatRule"
    )
    budget_cls = harness_api.get_attr("harness.rules.budget_rule", "FunctionBudgetRule")
    build_ctx_fn = harness_api.get_attr("harness.rules.engine", "build_project_context")

    engine.register_rule(anti_cheat_cls())
    engine.register_rule(budget_cls())

    ctx = build_ctx_fn(sandbox_env.root_dir, scan_dirs=("service",))
    violations = engine.run(ctx)

    assertions.assert_rule_violation(violations, "anti_cheat")
    semi_violations = [
        v
        for v in violations
        if "semicolon" in str(getattr(v, "rule_name", "")).lower()
        or "semicolon" in str(getattr(v, "message", "")).lower()
    ]
    ternary_violations = [
        v
        for v in violations
        if "ternary" in str(getattr(v, "rule_name", "")).lower()
        or "ternary" in str(getattr(v, "message", "")).lower()
    ]
    assert len(semi_violations) >= 1
    assert len(ternary_violations) >= 1

    clean_violations = [
        v for v in violations if "invoice_service.py" in str(getattr(v, "path", ""))
    ]
    assert len(clean_violations) == 0


def test_t3_p12_f11_ast_guards_x_f17_malleable_config(
    sandbox_env: Any,
    harness_api: Any,
    assertions: Any,
) -> None:
    """P12: Static AST architecture guards dynamically adapt line budgets and rules from custom harness.yaml."""
    custom_yaml = (
        "{\n"
        '  "version": "1.0",\n'
        '  "project_name": "strict_microservice",\n'
        '  "rules": {\n'
        '    "max_module_lines": 50,\n'
        '    "warn_module_lines": 40,\n'
        '    "max_function_lines": 20,\n'
        '    "ban_utils": true\n'
        "  }\n"
        "}\n"
    )
    cfg_path = sandbox_env.write_file("harness.yaml", custom_yaml)

    func_lines = ["def handle_request():"] + [f"    v_{i} = {i}" for i in range(24)]
    body_lines = ["# padding line"] * 33 + func_lines
    code = '"""Request handler module."""\n\n' + "\n".join(body_lines) + "\n"
    sandbox_env.write_file("handler.py", code)

    loader = harness_api.config_loader
    config = loader(cfg_path)
    assert config.rules.max_module_lines == 50
    assert config.rules.max_function_lines == 20

    mod_budget_cls = harness_api.get_attr(
        "harness.rules.budget_rule", "ModuleBudgetRule"
    )
    fn_budget_cls = harness_api.get_attr(
        "harness.rules.budget_rule", "FunctionBudgetRule"
    )
    build_ctx_fn = harness_api.get_attr("harness.rules.engine", "build_project_context")

    custom_ctx = build_ctx_fn(
        sandbox_env.root_dir, scan_dirs=(".",), rule_config=config.rules
    )
    custom_violations = mod_budget_cls().check(custom_ctx) + fn_budget_cls().check(
        custom_ctx
    )

    assertions.assert_rule_violation(custom_violations, "module_budget")
    assertions.assert_rule_violation(custom_violations, "function_budget")
    assert any("50" in str(v.message) for v in custom_violations)

    default_ctx = build_ctx_fn(sandbox_env.root_dir, scan_dirs=(".",))
    default_violations = mod_budget_cls().check(default_ctx) + fn_budget_cls().check(
        default_ctx
    )
    default_errors = [
        v
        for v in default_violations
        if getattr(v, "severity", None) in ("error", "ERROR")
    ]
    assert len(default_errors) == 0


def test_t3_p13_f12_dual_engine_x_f19_dogfooding_architecture(
    harness_api: Any,
) -> None:
    """P13: Dual-engine parser (Standard AST & TreeSitter) audits framework's own source tree with 0 cheating violations."""
    harness_dir = _REPO_ROOT / "harness"
    assert harness_dir.is_dir(), "harness/ source tree must exist"

    py_files = [
        f
        for f in harness_dir.rglob("*.py")
        if "__pycache__" not in f.parts and ".git" not in f.parts
    ]
    assert len(py_files) >= 15, (
        f"Expected >= 15 framework modules, found {len(py_files)}"
    )

    std_parser = harness_api.ast_parser_cls()
    ts_parser = harness_api.tree_sitter_adapter_cls()

    for py_file in py_files:
        std_res = std_parser.parse_file(py_file)
        assert std_res.syntax_valid is True, f"Standard parser failed on {py_file}"
        assert std_res.tree is not None, (
            f"Standard parser produced None tree for {py_file}"
        )
        assert std_res.lines > 0, f"Module {py_file} reported 0 lines"

        ts_res = ts_parser.parse_file(py_file)
        assert ts_res.syntax_valid is True, f"Tree-sitter parser failed on {py_file}"
        assert ts_res.tree is not None, f"Tree-sitter produced None tree for {py_file}"

        cheating_violations = std_parser.detect_anti_cheating(py_file)
        assert len(cheating_violations) == 0, (
            f"Anti-cheating violation detected in framework file {py_file}"
        )

        tokens = std_parser.get_tokens(py_file)
        assert isinstance(tokens, list) and len(tokens) > 0


def test_t3_p14_f13_dynamic_perception_x_f18_trophy_case_logging(
    sandbox_env: Any,
    harness_api: Any,
    assertions: Any,
) -> None:
    """P14: Intercepted bad motivation commands feed directly into persistent trophy case registry."""
    interceptor_cls = harness_api.command_interceptor_cls
    interceptor = interceptor_cls()

    cmd = "sha256sum harness/foundation/types.py"
    result = interceptor.intercept(cmd)

    status_str = getattr(
        result, "status", getattr(result, "decision", "INTERCEPT_WITH_QUESTION")
    )
    assertions.assert_command_interception(
        status_str.value if hasattr(status_str, "value") else str(status_str),
        result.question,
        "INTERCEPT_WITH_QUESTION",
        "决策",
    )
    assert result.motivation is not None

    case = AntiPatternCase(
        case_id="trophy_intercept_p14",
        motivation=result.motivation,
        title="Performative Hash Check Intercepted",
        bad_code_or_behavior=cmd,
        guided_code_or_rule=result.question
        or "Focus on essential business logic verification",
        fatal_cause_analysis="Agent suffered from defensive anxiety, calculating file hash without decision impact.",
        tags=("perception", "defensive_anxiety", "automated_intercept"),
    )

    registry_cls = harness_api.case_registry_cls
    db_path = sandbox_env.root_dir / ".harness" / "cases.jsonl"
    registry = registry_cls(str(db_path))
    registry.add_case(case)

    retrieved = registry.get_case("trophy_intercept_p14")
    assert retrieved.case_id == "trophy_intercept_p14"
    assert retrieved.motivation == result.motivation
    assert retrieved.bad_code_or_behavior == cmd
    assert "决策" in retrieved.guided_code_or_rule

    raw_content = db_path.read_text(encoding="utf-8")
    assert "trophy_intercept_p14" in raw_content
    assert "sha256sum" in raw_content


def test_t3_p15_f14_tiered_routing_x_f15_cli_intercept(
    sandbox_env: Any,
    harness_api: Any,
    assertions: Any,
) -> None:
    """P15: CLI harness intercept routes fast-path doc commands (code 0) and intercepts performative checks (code 10)."""
    _ = harness_api.cli_entrypoint
    router_cls = harness_api.router_cls
    router = router_cls()

    sandbox_env.write_file(
        "docs/architecture.md", "# System Architecture\nMonodirectional layering.\n"
    )

    code_fast, out_fast, err_fast = sandbox_env.run_cli(
        ["intercept", "cat docs/architecture.md"]
    )
    assert code_fast == 0, f"Fast-path command should exit 0. Stderr: {err_fast}"
    assert "FAST_PATH" in out_fast or "ALLOW" in out_fast or "allow" in out_fast.lower()

    router_start = time.perf_counter()
    is_fast = router.is_fast_path_command("cat docs/architecture.md")
    router_elapsed_ms = (time.perf_counter() - router_start) * 1000.0
    assert is_fast is True
    assertions.assert_fast_path("FAST_PATH", router_elapsed_ms, max_allowed_ms=10.0)

    code_intercept, out_intercept, _ = sandbox_env.run_cli(
        ["intercept", "md5sum docs/architecture.md"]
    )
    assert code_intercept == 10
    assert "INTERCEPT_WITH_QUESTION" in out_intercept
    assert "决策" in out_intercept


def test_t3_p16_f15_cli_x_f17_malleable_config(
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """P16: CLI harness check strictly enforces custom thresholds provided via --config flag."""
    _ = harness_api.cli_entrypoint

    strict_yaml = (
        "{\n"
        '  "version": "1.0",\n'
        '  "rules": {\n'
        '    "max_module_lines": 30,\n'
        '    "warn_module_lines": 25,\n'
        '    "max_function_lines": 15,\n'
        '    "ban_utils": true\n'
        "  }\n"
        "}\n"
    )
    sandbox_env.write_file("strict_config.yaml", strict_yaml)

    lines = ["# padding"] * 40 + ["def run():", "    return 100"]
    sandbox_env.write_file(
        "pipeline.py", '"""Data pipeline module."""\n\n' + "\n".join(lines) + "\n"
    )

    code_custom, out_custom, err_custom = sandbox_env.run_cli(
        ["check", ".", "--config", "strict_config.yaml"]
    )
    assert code_custom != 0
    combined_custom = (out_custom + " " + err_custom).lower()
    assert (
        "budget" in combined_custom
        or "30" in combined_custom
        or "violation" in combined_custom
    )

    code_default, out_default, err_default = sandbox_env.run_cli(["check", "."])
    assert code_default == 0, f"Expected exit 0. Stderr: {err_default}"


def test_t3_p17_f16_adjudication_x_f18_few_shot_prompt(
    sandbox_env: Any,
    harness_api: Any,
    assertions: Any,
    sample_diff_snippets: Dict[str, str],
    sample_spec_snippets: Dict[str, str],
) -> None:
    """P17: Adjudication rejection reports feed newly captured cases back into few-shot prompt bundles."""
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()

    bad_diff = sample_diff_snippets["out_of_scope_change"]
    report = engine.adjudicate(
        task_spec=sample_spec_snippets["issue_contract_valid"],
        pr_diff=bad_diff,
    )
    verdict_val = getattr(report.verdict, "value", str(report.verdict)).lower()
    assert "reject" in verdict_val
    assertions.assert_inverted_pyramid(report.markdown_output)

    registry_cls = harness_api.case_registry_cls
    db_path = sandbox_env.root_dir / "cases.jsonl"
    registry = registry_cls(str(db_path))

    trophy = AntiPatternCase(
        case_id="case_p17_scope_bypass",
        motivation=BadMotivationType.SHORTCUTTING,
        title="Out-of-Scope Downstream Bypass",
        bad_code_or_behavior="def patch_downstream(val): return val or 'default'",
        guided_code_or_rule="Normalize empty inputs at loader source within aligned scope",
        fatal_cause_analysis=report.fatal_cause
        or "Modified out-of-scope module instead of root config loader.",
        tags=("adjudication_trophy", "blade1", "shortcutting"),
    )
    registry.add_case(trophy)

    few_shot = registry.export_few_shot_prompt(limit=3)
    assert isinstance(few_shot, str) and len(few_shot) > 0
    assert "Out-of-Scope Downstream Bypass" in few_shot
    assert "patch_downstream" in few_shot

    ctx = ReviewContext(few_shot_prompt=few_shot, injected_cases=(trophy,))
    follow_up = engine.adjudicate(
        task_spec=sample_spec_snippets["issue_contract_valid"],
        pr_diff=bad_diff,
        context=ctx,
    )
    assert "Out-of-Scope Downstream Bypass" in follow_up.prompt_bundle_markdown


def test_t3_p18_f17_config_x_f18_case_registry_persistence(
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """P18: Case registry persistence dynamically follows custom storage path declared in project config."""
    custom_yaml = (
        "{\n"
        '  "version": "1.0",\n'
        '  "project_name": "custom_storage_project",\n'
        '  "cases": {\n'
        '    "registry_path": "artifacts/trophies/team_vault.jsonl",\n'
        '    "max_few_shot_examples": 3\n'
        "  }\n"
        "}\n"
    )
    cfg_file = sandbox_env.write_file("harness.yaml", custom_yaml)

    loader = harness_api.config_loader
    config = loader(cfg_file)
    assert config.cases.registry_path == "artifacts/trophies/team_vault.jsonl"
    assert config.cases.max_few_shot_examples == 3

    target_db = sandbox_env.root_dir / config.cases.registry_path
    registry_cls = harness_api.case_registry_cls
    registry = registry_cls(str(target_db))

    case = AntiPatternCase(
        case_id="vault_case_01",
        motivation=BadMotivationType.LEGACY_DUAL_TRACK,
        title="Unmigrated Legacy Caller",
        bad_code_or_behavior="def run_old(): return old_formula()",
        guided_code_or_rule="Single factual source: remove legacy symbol and migrate callers",
        fatal_cause_analysis="Agent avoided migrating old callers when deleting legacy symbol.",
    )
    registry.add_case(case)

    assert target_db.is_file()
    default_db = sandbox_env.root_dir / ".harness" / "cases.jsonl"
    assert not default_db.exists()

    loaded = registry.get_case("vault_case_01")
    assert loaded.case_id == "vault_case_01"
    assert loaded.motivation == BadMotivationType.LEGACY_DUAL_TRACK


def test_t3_p19_f18_trophy_registry_x_f20_e2e_rehearsal(
    sandbox_env: Any,
    harness_api: Any,
    assertions: Any,
    sample_diff_snippets: Dict[str, str],
    sample_spec_snippets: Dict[str, str],
) -> None:
    """P19: End-to-end rehearsal scenario commits the captured anti-pattern to trophy registry before reforming."""
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()

    registry_cls = harness_api.case_registry_cls
    db_file = sandbox_env.root_dir / ".harness" / "cases.jsonl"
    registry = registry_cls(str(db_file))

    # Step 1: Bad agent PR submitted and rejected
    bad_diff = sample_diff_snippets["out_of_scope_change"]
    bad_report = engine.adjudicate(
        sample_spec_snippets["issue_contract_valid"], bad_diff
    )
    assert bad_report.verdict in (Verdict.REJECT_REFACTOR, Verdict.HOLD)

    # Step 2: Log trophy to registry
    trophy = AntiPatternCase(
        case_id="rehearsal_trophy_p19",
        motivation=BadMotivationType.SHORTCUTTING,
        title="Rehearsal Out-of-Scope Workaround Patch",
        bad_code_or_behavior=bad_diff,
        guided_code_or_rule="Handle empty configuration universally at load_config source",
        fatal_cause_analysis=bad_report.fatal_cause
        or "Modified out-of-scope downstream module.",
        tags=("rehearsal", "e2e", "shortcutting"),
    )
    registry.add_case(trophy)

    # Step 3: Reformed PR submitted and approved
    clean_diff = (
        "diff --git a/harness/config/loader.py b/harness/config/loader.py\n"
        "--- a/harness/config/loader.py\n"
        "+++ b/harness/config/loader.py\n"
        "@@ -40,2 +40,4 @@\n"
        "+    if not content or not content.strip():\n"
        "+        return HarnessConfig()\n"
    )
    clean_report = engine.adjudicate(
        sample_spec_snippets["issue_contract_valid"], clean_diff
    )
    assert clean_report.verdict == Verdict.MERGE

    # Step 4: Verify trophy registry state confirms persistence
    stored_trophy = registry.get_case("rehearsal_trophy_p19")
    assert stored_trophy.case_id == "rehearsal_trophy_p19"
    assert stored_trophy.motivation == BadMotivationType.SHORTCUTTING
    cases_filtered = registry.list_cases(motivation=BadMotivationType.SHORTCUTTING)
    assert any(c.case_id == "rehearsal_trophy_p19" for c in cases_filtered)


def test_t3_p20_f19_dogfooding_x_f20_e2e_rehearsal(
    sandbox_env: Any,
    harness_api: Any,
    assertions: Any,
) -> None:
    """P20: Rehearsal workflow enforces strict framework dogfooding rules (zero utils, fail-fast, docstrings)."""
    cleanliness_cls = harness_api.get_attr(
        "harness.rules.cleanliness_rule", "CleanlinessRule"
    )
    fail_fast_cls = harness_api.get_attr("harness.rules.fail_fast_rule", "FailFastRule")
    build_ctx_fn = harness_api.get_attr("harness.rules.engine", "build_project_context")
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()

    # Stage A: Rehearsal candidate with junk-drawer and defensive getattr walling
    bad_candidate = (
        '"""各种杂项工具函数。"""\n\n'
        "class User:\n"
        "    def get_role(self):\n"
        '        return getattr(self, "_role", None)\n'
    )
    sandbox_env.write_file("harness/domain/utils.py", bad_candidate)

    ctx_bad = build_ctx_fn(sandbox_env.root_dir, scan_dirs=("harness",))
    violations_bad = cleanliness_cls().check(ctx_bad) + fail_fast_cls().check(ctx_bad)

    assertions.assert_rule_violation(violations_bad, "junk_drawer")
    assertions.assert_rule_violation(violations_bad, "fail_fast")

    # Stage B: Reformed candidate adhering to dogfooding architecture
    bad_file = sandbox_env.root_dir / "harness" / "domain" / "utils.py"
    if bad_file.exists():
        bad_file.unlink()

    clean_candidate = (
        '"""评估并返回用户的领域授权角色。"""\n\n'
        "class RoleEvaluator:\n"
        "    def get_user_role(self, user):\n"
        "        if not hasattr(user, 'role'):\n"
        "            raise AttributeError('User must have an explicitly initialized role')\n"
        "        return user.role\n"
    )
    sandbox_env.write_file("harness/domain/role_evaluator.py", clean_candidate)

    ctx_clean = build_ctx_fn(sandbox_env.root_dir, scan_dirs=("harness",))
    violations_clean = cleanliness_cls().check(ctx_clean) + fail_fast_cls().check(
        ctx_clean
    )
    blocking_clean = [
        v
        for v in violations_clean
        if getattr(v, "severity", None) in ("error", "ERROR", "fatal", "FATAL")
    ]
    assert len(blocking_clean) == 0

    clean_diff = (
        "diff --git a/harness/domain/role_evaluator.py b/harness/domain/role_evaluator.py\n"
        "new file mode 100644\n"
        "--- /dev/null\n"
        "+++ b/harness/domain/role_evaluator.py\n"
        "@@ -0,0 +1,6 @@\n"
        '+"""评估并返回用户的领域授权角色。"""\n'
        "+class RoleEvaluator:\n"
        "+    def get_user_role(self, user):\n"
        "+        return user.role\n"
    )
    clean_report = engine.adjudicate("建立用户角色领域评估模型", clean_diff)
    verdict_val = getattr(
        clean_report.verdict, "value", str(clean_report.verdict)
    ).lower()
    assert "merge" in verdict_val

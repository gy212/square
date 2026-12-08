# -*- coding: utf-8 -*-
"""Tier 3: Pairwise Static Architecture, AST & Config Interaction Tests.

This module covers pairwise interactions centered on static AST rules, dual-engine parsing,
configurable budgets, and framework dogfooding:
- P03: F3 (Value Closure) <-> F11 (AST Ratchet Layering)
- P06: F6 (Single Responsibility) <-> F11 (AST Cleanliness & Pure Init)
- P08: F8 (Fail-Fast) <-> F11 (AST Defensive getattr & Swallow Ban)
- P11: F11 (AST Architecture Guards) <-> F12 (Dual-Engine Anti-Cheat)
- P12: F11 (AST Guards) <-> F17 (Malleable Configuration)
- P13: F12 (Dual-Engine Parser) <-> F19 (Framework Dogfooding)
- P16: F15 (CLI Check Dispatch) <-> F17 (Malleable Configuration)
- P20: F19 (Framework Dogfooding) <-> F20 (E2E Rehearsal Clean Code)
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[3]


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

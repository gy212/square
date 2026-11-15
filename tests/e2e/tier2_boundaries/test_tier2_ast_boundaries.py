# -*- coding: utf-8 -*-
"""Tier 2: AST Architecture Guards & Dynamic Gate Boundary Tests (F11 ~ F14).

This module implements boundary value analysis (BVA) and corner case tests for:
- F11: Static AST Architecture Guards (5 tests)
- F12: Dual-Engine Parser & Anti-Cheating (5 tests)
- F13: Dynamic Perception & Heuristic Questions (5 tests)
- F14: Intelligent Tiered Routing (5 tests)

Total: Exactly 20 tests.
"""

from __future__ import annotations

import time
from typing import Any

from harness.foundation.types import (
    Severity,
)


# ===========================================================================
# Feature 11: Static AST Architecture Guards (F11, 5 Tests)
# ===========================================================================


def test_t2_f11_bva_module_exactly_800_lines(
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """F11.BVA.1: Module with exactly 800 physical lines passes maximum budget with 0 errors."""
    from harness.rules.budget_rule import ModuleBudgetRule
    from harness.rules.engine import build_project_context

    code = (
        "\n".join(
            ["# line budget test"] * 798 + ["def boundary_ok():", "    return 42"]
        )
        + "\n"
    )
    sandbox_env.write_file("harness/module_800.py", code)
    ctx = build_project_context(sandbox_env.root_dir, scan_dirs=("harness",))
    violations = ModuleBudgetRule().check(ctx)

    error_violations = [
        v
        for v in violations
        if v.severity == Severity.ERROR and v.path.endswith("module_800.py")
    ]
    assert len(error_violations) == 0


def test_t2_f11_bva_module_801_lines(
    sandbox_env: Any,
    harness_api: Any,
    assertions: Any,
) -> None:
    """F11.BVA.2: Module with exactly 801 physical lines fails maximum budget with Severity.ERROR."""
    from harness.rules.budget_rule import ModuleBudgetRule
    from harness.rules.engine import build_project_context

    code = (
        "\n".join(
            ["# line budget test"] * 799 + ["def boundary_fail():", "    return 42"]
        )
        + "\n"
    )
    sandbox_env.write_file("harness/module_801.py", code)
    ctx = build_project_context(sandbox_env.root_dir, scan_dirs=("harness",))
    violations = ModuleBudgetRule().check(ctx)

    assertions.assert_rule_violation(violations, "module_budget")
    error_violations = [
        v
        for v in violations
        if v.severity == Severity.ERROR and v.path.endswith("module_801.py")
    ]
    assert len(error_violations) == 1
    assert "801" in error_violations[0].message and "800" in error_violations[0].message


def test_t2_f11_bva_function_exactly_100_lines(
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """F11.BVA.3: Function spanning exactly 100 lines passes function budget with 0 violations."""
    from harness.rules.budget_rule import FunctionBudgetRule
    from harness.rules.engine import build_project_context

    lines = ["def func_100_lines():"] + [f"    x_{i} = {i}" for i in range(99)]
    code = '"""Module docstring."""\n\n' + "\n".join(lines) + "\n"
    sandbox_env.write_file("harness/fn_100.py", code)

    ctx = build_project_context(sandbox_env.root_dir, scan_dirs=("harness",))
    violations = FunctionBudgetRule().check(ctx)
    fn_violations = [v for v in violations if v.path.endswith("fn_100.py")]
    assert len(fn_violations) == 0


def test_t2_f11_bva_function_101_lines(
    sandbox_env: Any,
    harness_api: Any,
    assertions: Any,
) -> None:
    """F11.BVA.4: Function spanning exactly 101 lines fails function budget with Severity.ERROR."""
    from harness.rules.budget_rule import FunctionBudgetRule
    from harness.rules.engine import build_project_context

    lines = ["def func_101_lines():"] + [f"    x_{i} = {i}" for i in range(100)]
    code = '"""Module docstring."""\n\n' + "\n".join(lines) + "\n"
    sandbox_env.write_file("harness/fn_101.py", code)

    ctx = build_project_context(sandbox_env.root_dir, scan_dirs=("harness",))
    violations = FunctionBudgetRule().check(ctx)

    assertions.assert_rule_violation(violations, "function_budget")
    fn_violations = [v for v in violations if v.path.endswith("fn_101.py")]
    assert len(fn_violations) == 1
    assert "101" in fn_violations[0].message and "100" in fn_violations[0].message


def test_t2_f11_bva_cyclical_import_in_type_checking(
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """F11.BVA.5: Circular import between modules inside if TYPE_CHECKING: produces 0 cycle violations."""
    sandbox_env.write_file(
        "harness/mod_a.py",
        '"""Module A."""\nfrom typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    import harness.mod_b\ndef run_a() -> None:\n    pass\n',
    )
    sandbox_env.write_file(
        "harness/mod_b.py",
        '"""Module B."""\nimport harness.mod_a\ndef run_b() -> None:\n    pass\n',
    )
    engine_cls = harness_api.rules_engine_cls
    engine = engine_cls()
    violations = engine.check_cycles(sandbox_env.root_dir)
    assert len(violations) == 0


# ===========================================================================
# Feature 12: Dual-Engine Parser & Anti-Cheating (F12, 5 Tests)
# ===========================================================================


def test_t2_f12_bva_semicolon_inside_string_literal(
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """F12.BVA.1: Semicolons within string literals do not trigger anti-cheating violations."""
    code = (
        '"""Database queries."""\n'
        "def get_query() -> str:\n"
        '    return "SELECT id, name FROM users; DELETE FROM audit_log; INSERT INTO cache VALUES (1);"\n'
    )
    parser_cls = harness_api.ast_parser_cls
    parser = parser_cls()
    target = sandbox_env.write_file("clean_query.py", code)
    violations = parser.detect_anti_cheating(target)
    semi_violations = [
        v for v in violations if "semicolon" in getattr(v, "rule_name", str(v)).lower()
    ]
    assert len(semi_violations) == 0


def test_t2_f12_bva_semicolon_inside_comment(
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """F12.BVA.2: Semicolons used in comments do not trigger anti-cheating violations."""
    code = (
        '"""Documentation module."""\n'
        "# Step 1: Initialize context; Step 2: Load configuration; Step 3: Execute;\n"
        "def execute():\n"
        "    # Internal comment; do not remove; critical section\n"
        "    pass\n"
    )
    parser_cls = harness_api.ast_parser_cls
    parser = parser_cls()
    target = sandbox_env.write_file("comment_semi.py", code)
    violations = parser.detect_anti_cheating(target)
    semi_violations = [
        v for v in violations if "semicolon" in getattr(v, "rule_name", str(v)).lower()
    ]
    assert len(semi_violations) == 0


def test_t2_f12_bva_multiple_semicolons_on_one_line(
    sandbox_env: Any,
    harness_api: Any,
    assertions: Any,
) -> None:
    """F12.BVA.3: Detects 4 statements chained with semicolons on a single line."""
    code = (
        '"""Cheating module."""\n'
        "def cheat():\n"
        "    a = 1; b = 2; c = 3; d = 4;\n"
        "    return a + b + c + d\n"
    )
    parser_cls = harness_api.ast_parser_cls
    parser = parser_cls()
    target = sandbox_env.write_file("multi_semi.py", code)
    violations = parser.detect_anti_cheating(target)
    assertions.assert_rule_violation(violations, "semicolon")


def test_t2_f12_bva_nested_ternary_across_lines(
    sandbox_env: Any,
    harness_api: Any,
    assertions: Any,
) -> None:
    """F12.BVA.4: Flags multiline nested ternary expression via AST structural walk."""
    code = (
        '"""Multiline nested ternary."""\n'
        "def choose(a, b, c):\n"
        "    return (\n"
        "        1\n"
        "        if a\n"
        "        else (\n"
        "            2\n"
        "            if b\n"
        "            else (\n"
        "                3\n"
        "                if c\n"
        "                else 4\n"
        "            )\n"
        "        )\n"
        "    )\n"
    )
    parser_cls = harness_api.ast_parser_cls
    parser = parser_cls()
    target = sandbox_env.write_file("nested_ternary.py", code)
    violations = parser.detect_anti_cheating(target)
    assertions.assert_rule_violation(violations, "ternary")


def test_t2_f12_bva_single_line_lambda(
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """F12.BVA.5: Single-line lambda definitions are expressions and do not trigger compound violations."""
    code = (
        '"""Lambda definition module."""\n'
        "def register_callbacks():\n"
        "    double = lambda x: x * 2\n"
        "    identity = lambda v: v\n"
        "    return [double(10), identity(20)]\n"
    )
    parser_cls = harness_api.ast_parser_cls
    parser = parser_cls()
    target = sandbox_env.write_file("lambda_expr.py", code)
    violations = parser.detect_anti_cheating(target)
    compound_violations = [
        v for v in violations if "compound" in getattr(v, "rule_name", str(v)).lower()
    ]
    assert len(compound_violations) == 0


# ===========================================================================
# Feature 13: Dynamic Perception & Heuristic Questions (F13, 5 Tests)
# ===========================================================================


def test_t2_f13_bva_hash_command_with_flags(
    harness_api: Any,
    assertions: Any,
) -> None:
    """F13.BVA.1: Intercepts hash command with multiple short/long flags (md5sum -b --quiet)."""
    command = "md5sum -b --quiet file.bin"
    interceptor_cls = harness_api.command_interceptor_cls
    interceptor = interceptor_cls()
    result = interceptor.intercept(command)
    status_val = getattr(result, "status", getattr(result, "decision", None))
    assertions.assert_command_interception(
        status_val, result.question, "INTERCEPT_WITH_QUESTION", "决策"
    )
    assert result.matched_rule == "purposeless_hash_check"


def test_t2_f13_bva_git_hash_object(
    harness_api: Any,
    assertions: Any,
) -> None:
    """F13.BVA.2: Intercepts git hash-object invocation as purposeless defensive self-check."""
    command = "git hash-object file.txt"
    interceptor_cls = harness_api.command_interceptor_cls
    interceptor = interceptor_cls()
    result = interceptor.intercept(command)
    status_val = getattr(result, "status", getattr(result, "decision", None))
    assertions.assert_command_interception(
        status_val, result.question, "INTERCEPT_WITH_QUESTION", "决策"
    )
    assert result.matched_rule == "purposeless_hash_check"


def test_t2_f13_bva_unconstrained_test_with_coverage(
    harness_api: Any,
    assertions: Any,
) -> None:
    """F13.BVA.3: Intercepts sweeping test run with coverage flag without target file."""
    command = "pytest --cov=."
    interceptor_cls = harness_api.command_interceptor_cls
    interceptor = interceptor_cls()
    result = interceptor.intercept(command)
    status_val = getattr(result, "status", getattr(result, "decision", None))
    assertions.assert_command_interception(
        status_val, result.question, "INTERCEPT_WITH_QUESTION", "决策"
    )
    assert result.matched_rule == "unconstrained_test_run"


def test_t2_f13_bva_alias_for_pytest(
    harness_api: Any,
    assertions: Any,
) -> None:
    """F13.BVA.4: Intercepts unconstrained unittest test discovery as sweeping test run."""
    command = "python -m unittest discover"
    interceptor_cls = harness_api.command_interceptor_cls
    interceptor = interceptor_cls()
    result = interceptor.intercept(command)
    status_val = getattr(result, "status", getattr(result, "decision", None))
    assertions.assert_command_interception(
        status_val, result.question, "INTERCEPT_WITH_QUESTION", "决策"
    )


def test_t2_f13_bva_mixed_command_chain(
    harness_api: Any,
    assertions: Any,
) -> None:
    """F13.BVA.5: Splits chained shell commands and intercepts hash command in chain."""
    command = "git add . && md5sum test.py"
    interceptor_cls = harness_api.command_interceptor_cls
    interceptor = interceptor_cls()
    result = interceptor.intercept(command)
    status_val = getattr(result, "status", getattr(result, "decision", None))
    assertions.assert_command_interception(
        status_val, result.question, "INTERCEPT_WITH_QUESTION", "决策"
    )
    assert result.matched_rule == "purposeless_hash_check"


# ===========================================================================
# Feature 14: Intelligent Tiered Routing (F14, 5 Tests)
# ===========================================================================


def test_t2_f14_bva_empty_file_list(
    harness_api: Any,
) -> None:
    """F14.BVA.1: Routing an empty modified file list safely defaults to FAST_PATH."""
    router_cls = harness_api.router_cls
    router = router_cls()
    action = router.route([])
    val_str = action.value if hasattr(action, "value") else str(action)
    assert val_str.upper() == "FAST_PATH"


def test_t2_f14_bva_unknown_file_extension(
    harness_api: Any,
) -> None:
    """F14.BVA.2: Unrecognized file extensions (.xyz) default to STRICT_GATE."""
    router_cls = harness_api.router_cls
    router = router_cls()
    action = router.route(["data/model.xyz"])
    val_str = action.value if hasattr(action, "value") else str(action)
    assert val_str.upper() in ("STRICT_GATE", "BLOCK")


def test_t2_f14_bva_1000_markdown_files(
    harness_api: Any,
    assertions: Any,
) -> None:
    """F14.BVA.3: Batch of 1,000 markdown files routes via FAST_PATH within <10ms SLA."""
    files = [f"docs/section_{i // 10}/guide_{i}.md" for i in range(1000)]
    router_cls = harness_api.router_cls
    router = router_cls()
    start = time.perf_counter()
    action = router.route(files)
    elapsed_ms = (time.perf_counter() - start) * 1000.0
    action_val = action.value if hasattr(action, "value") else str(action)
    assertions.assert_fast_path(action_val, elapsed_ms, max_allowed_ms=10.0)


def test_t2_f14_bva_hidden_dotfile_md(
    harness_api: Any,
) -> None:
    """F14.BVA.4: Hidden dotfiles with markdown extension (.hidden.md) route to FAST_PATH."""
    files = [".hidden.md", ".notes/architecture_notes.md"]
    router_cls = harness_api.router_cls
    router = router_cls()
    action = router.route(files)
    val_str = action.value if hasattr(action, "value") else str(action)
    assert val_str.upper() == "FAST_PATH"


def test_t2_f14_bva_python_file_in_docs_folder(
    harness_api: Any,
) -> None:
    """F14.BVA.5: Python script inside doc folder (docs/conf.py) forces STRICT_GATE."""
    files = ["docs/conf.py"]
    router_cls = harness_api.router_cls
    router = router_cls()
    action = router.route(files)
    val_str = action.value if hasattr(action, "value") else str(action)
    assert val_str.upper() in ("STRICT_GATE", "BLOCK")

# -*- coding: utf-8 -*-
"""Tier 1: AST Architecture Guards & Dynamic Perception Tests (F11 ~ F14).

This module implements category-partition feature coverage tests for:
- F11: Static AST Architecture Guards (5 tests)
- F12: Dual-Engine Parser & Anti-Cheating (5 tests)
- F13: Dynamic Perception & Heuristic Questions (5 tests)
- F14: Intelligent Tiered Routing (5 tests)
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Dict

from harness.config.schema import RuleConfig
from harness.foundation.types import ExecutionContext

_REPO_ROOT = Path(__file__).resolve().parents[3]


# ===========================================================================
# Feature 11: Static AST Architecture Guards (F11, 5 Tests)
# ===========================================================================


def test_t1_f11_layering_rule_detects_reverse_import(
    sandbox_env: Any,
    harness_api: Any,
    sample_code_snippets: Dict[str, str],
    assertions: Any,
) -> None:
    """F11.1: AST layering rule flags reverse / upward imports across system layers."""
    code = sample_code_snippets["violation_reverse_layering"]
    sandbox_env.write_file("harness/ast/custom_parser.py", code)

    engine_cls = harness_api.rules_engine_cls
    engine = engine_cls()
    violations = engine.check_layering(sandbox_env.root_dir)
    assertions.assert_rule_violation(violations, "layering")


def test_t1_f11_cycles_tarjan_algorithm(
    sandbox_env: Any,
    harness_api: Any,
    sample_code_snippets: Dict[str, str],
    assertions: Any,
) -> None:
    """F11.2: Tarjan SCC algorithm detects circular import dependencies between modules."""
    sandbox_env.write_file(
        "module_a.py", sample_code_snippets["violation_cyclic_module_a"]
    )
    sandbox_env.write_file(
        "module_b.py", sample_code_snippets["violation_cyclic_module_b"]
    )

    engine_cls = harness_api.rules_engine_cls
    engine = engine_cls()
    violations = engine.check_cycles(sandbox_env.root_dir)
    assertions.assert_rule_violation(violations, "cycle")


def test_t1_f11_private_symbol_access_check(
    sandbox_env: Any,
    harness_api: Any,
    sample_code_snippets: Dict[str, str],
    assertions: Any,
) -> None:
    """F11.3: Catches cross-module unauthorized access to private symbols starting with _."""
    sandbox_env.write_file(
        "harness/foundation/types.py",
        '"""基础类型定义。"""\n\n_internal_secret_cache = {}\n',
    )
    sandbox_env.write_file(
        "caller.py", sample_code_snippets["violation_private_symbol_access"]
    )

    engine_cls = harness_api.rules_engine_cls
    engine = engine_cls()
    violations = engine.check_private_symbols(sandbox_env.root_dir)
    assertions.assert_rule_violation(violations, "private")


def test_t1_f11_primitive_single_entry_check(
    sandbox_env: Any,
    harness_api: Any,
    assertions: Any,
) -> None:
    """F11.4: Restricted primitives (os.replace) are prohibited outside atomic IO module."""
    sandbox_env.write_file(
        "service/storage.py",
        '"""存储服务。"""\nimport os\n\ndef save_data(src: str, dst: str) -> None:\n    os.replace(src, dst)\n',
    )
    engine_cls = harness_api.rules_engine_cls
    engine = engine_cls(
        config=RuleConfig(atomic_io_allowed_paths=("harness/foundation/atomic_io.py",))
    )
    violations = engine.check_primitives(sandbox_env.root_dir)
    assertions.assert_rule_violation(violations, "primitive")


def test_t1_f11_ratchet_rejects_unregistered_growth(
    harness_api: Any,
) -> None:
    """F11.5: Ratchet monotonic ledger rejects unlisted violations or count growth."""
    engine_cls = harness_api.rules_engine_cls
    engine = engine_cls()
    ratchet_fn = getattr(engine, "check_ratchet", None) or harness_api.get_attr(
        "harness.rules.ratchet", "ratchet"
    )
    baseline = {"mod_x -> mod_y": 1}
    actual_growth = {"mod_x -> mod_y": 2}
    try:
        errors = ratchet_fn(
            actual=actual_growth, allowed=baseline, rule_name="layering"
        )
    except TypeError:
        errors = ratchet_fn("layering", actual_growth, baseline)
    assert len(errors) > 0
    assert any(
        "超过登记值" in err or "新增违规" in err or "growth" in err.lower()
        for err in errors
    )


# ===========================================================================
# Feature 12: Dual-Engine Parser & Anti-Cheating (F12, 5 Tests)
# ===========================================================================


def test_t1_f12_detects_semicolon_chaining(
    sandbox_env: Any,
    harness_api: Any,
    sample_code_snippets: Dict[str, str],
    assertions: Any,
) -> None:
    """F12.1: Detects semicolon chaining used to pack statements into a single line."""
    target_file = sandbox_env.write_file(
        "cheating_semi.py", sample_code_snippets["violation_compression_semicolon"]
    )
    parser_cls = harness_api.ast_parser_cls
    parser = parser_cls()
    violations = parser.detect_anti_cheating(target_file)
    assertions.assert_rule_violation(violations, "semicolon")


def test_t1_f12_detects_nested_ternary(
    sandbox_env: Any,
    harness_api: Any,
    sample_code_snippets: Dict[str, str],
    assertions: Any,
) -> None:
    """F12.2: Detects nested ternary conditional expressions used to bypass line budgets."""
    target_file = sandbox_env.write_file(
        "cheating_ternary.py", sample_code_snippets["violation_compression_ternary"]
    )
    parser_cls = harness_api.ast_parser_cls
    parser = parser_cls()
    violations = parser.detect_anti_cheating(target_file)
    assertions.assert_rule_violation(violations, "ternary")


def test_t1_f12_detects_single_line_compound(
    sandbox_env: Any,
    harness_api: Any,
    sample_code_snippets: Dict[str, str],
    assertions: Any,
) -> None:
    """F12.3: Detects single-line compound statements (def/if on same line as body)."""
    target_file = sandbox_env.write_file(
        "cheating_compound.py", sample_code_snippets["violation_single_line_compound"]
    )
    parser_cls = harness_api.ast_parser_cls
    parser = parser_cls()
    violations = parser.detect_anti_cheating(target_file)
    assertions.assert_rule_violation(violations, "compound")


def test_t1_f12_tree_sitter_adapter_with_fallback(
    sandbox_env: Any,
    harness_api: Any,
    sample_code_snippets: Dict[str, str],
) -> None:
    """F12.4: TreeSitter parser falls back gracefully to standard AST without raising."""
    target_file = sandbox_env.write_file(
        "clean.py", sample_code_snippets["clean_module"]
    )
    ts_cls = harness_api.tree_sitter_adapter_cls
    ts_parser = ts_cls()
    result = ts_parser.parse_file(target_file)
    assert result is not None
    assert hasattr(result, "tree") and result.tree is not None
    assert result.lines > 0


def test_t1_f12_token_stream_generation(
    sandbox_env: Any,
    harness_api: Any,
    sample_code_snippets: Dict[str, str],
) -> None:
    """F12.5: Generates accurate lexical token stream preserving positions and token types."""
    target_file = sandbox_env.write_file(
        "clean.py", sample_code_snippets["clean_module"]
    )
    parser_cls = harness_api.ast_parser_cls
    parser = parser_cls()
    tokens = parser.get_tokens(target_file)
    assert isinstance(tokens, list) and len(tokens) > 0
    token_strings = [
        t.string
        if hasattr(t, "string")
        else (t[1] if isinstance(t, (tuple, list)) else "")
        for t in tokens
    ]
    assert "def" in token_strings


# ===========================================================================
# Feature 13: Dynamic Perception & Heuristic Questions (F13, 5 Tests)
# ===========================================================================


def test_t1_f13_intercepts_hash_verification_command(
    harness_api: Any,
    assertions: Any,
) -> None:
    """F13.1: Intercepts purposeless file hashing command (md5sum)."""
    interceptor_cls = harness_api.command_interceptor_cls
    interceptor = interceptor_cls()
    result = interceptor.intercept("md5sum harness/foundation/types.py")
    status_val = getattr(
        result, "status", getattr(result, "decision", "INTERCEPT_WITH_QUESTION")
    )
    assertions.assert_command_interception(
        status_val.value if hasattr(status_val, "value") else str(status_val),
        result.question,
        "INTERCEPT_WITH_QUESTION",
        "决策",
    )


def test_t1_f13_intercepts_unconstrained_full_test_run(
    harness_api: Any,
    assertions: Any,
) -> None:
    """F13.2: Intercepts sweeping unconstrained full test runs on isolated changes."""
    interceptor_cls = harness_api.command_interceptor_cls
    interceptor = interceptor_cls()
    ctx = ExecutionContext(
        command="pytest",
        working_dir=str(_REPO_ROOT),
        modified_files=("harness/config/loader.py",),
    )
    result = interceptor.intercept("pytest", ctx)
    status_val = getattr(
        result, "status", getattr(result, "decision", "INTERCEPT_WITH_QUESTION")
    )
    assertions.assert_command_interception(
        status_val.value if hasattr(status_val, "value") else str(status_val),
        result.question,
        "INTERCEPT_WITH_QUESTION",
        "决策",
    )


def test_t1_f13_allows_safe_query_command(
    harness_api: Any,
) -> None:
    """F13.3: Permissively allows non-defensive information query commands (git status)."""
    interceptor_cls = harness_api.command_interceptor_cls
    interceptor = interceptor_cls()
    for cmd in ("git status", "ls -la"):
        res = interceptor.intercept(cmd)
        status_val = getattr(res, "status", getattr(res, "decision", None))
        val_str = status_val.value if hasattr(status_val, "value") else str(status_val)
        assert val_str in ("ALLOW", "allow")


def test_t1_f13_generates_reflective_question(
    harness_api: Any,
) -> None:
    """F13.4: Generates reflective question challenging defensive anxiety."""
    interceptor_cls = harness_api.command_interceptor_cls
    interceptor = interceptor_cls()
    result = interceptor.intercept("sha256sum README.md")
    assert result.question is not None
    assert "决策" in result.question
    assert "业务核心" in result.question


def test_t1_f13_exit_code_on_interception(
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """F13.5: CLI returns standardized exit code 10 on dynamic command interception."""
    _ = harness_api.cli_entrypoint
    code, stdout, stderr = sandbox_env.run_cli(["intercept", "md5sum core.py"])
    assert code == 10
    assert "INTERCEPT_WITH_QUESTION" in stdout or "决策" in stdout


# ===========================================================================
# Feature 14: Intelligent Tiered Routing (F14, 5 Tests)
# ===========================================================================


def test_t1_f14_fast_path_for_pure_markdown(
    harness_api: Any,
) -> None:
    """F14.1: Direct fast-path bypass for pure markdown documentation changes."""
    router_cls = harness_api.router_cls
    router = router_cls()
    action = router.route(
        ["README.md", "docs/architecture.md", "specs/cognitive_scaffolding.md"]
    )
    val_str = action.value if hasattr(action, "value") else str(action)
    assert val_str.upper() == "FAST_PATH"


def test_t1_f14_fast_path_for_config_only(
    harness_api: Any,
) -> None:
    """F14.2: Direct fast-path bypass for non-code configuration edits."""
    router_cls = harness_api.router_cls
    router = router_cls()
    action = router.route(["config.yaml", "settings.json", ".gitignore"])
    val_str = action.value if hasattr(action, "value") else str(action)
    assert val_str.upper() == "FAST_PATH"


def test_t1_f14_strict_gate_for_python_logic(
    harness_api: Any,
) -> None:
    """F14.3: Routes Python logic modifications (.py) to strict gate inspection."""
    router_cls = harness_api.router_cls
    router = router_cls()
    action = router.route(["harness/rules/engine.py"])
    val_str = action.value if hasattr(action, "value") else str(action)
    assert val_str.upper() in ("STRICT_GATE", "BLOCK")


def test_t1_f14_strict_gate_for_mixed_changes(
    harness_api: Any,
) -> None:
    """F14.4: Enforces strict gate for mixed changes containing both docs and code."""
    router_cls = harness_api.router_cls
    router = router_cls()
    action = router.route(["README.md", "docs/spec.md", "harness/perception/router.py"])
    val_str = action.value if hasattr(action, "value") else str(action)
    assert val_str.upper() != "FAST_PATH"


def test_t1_f14_fast_path_latency_budget(
    harness_api: Any,
    assertions: Any,
) -> None:
    """F14.5: Fast-path routing decision executes within 10.0ms SLA budget."""
    router_cls = harness_api.router_cls
    router = router_cls()
    files = [f"docs/doc_{i}.md" for i in range(20)] + [
        f"config/conf_{i}.json" for i in range(10)
    ]

    router.route(files)  # warmup

    start = time.perf_counter()
    iterations = 100
    for _ in range(iterations):
        router.route(files)
    elapsed_ms = ((time.perf_counter() - start) / iterations) * 1000.0

    assertions.assert_fast_path("FAST_PATH", elapsed_ms, max_allowed_ms=10.0)

"""Comprehensive unit test suite for all 13 architecture and ratchet rules."""

import ast
from pathlib import Path

import pytest

from harness.config.schema import RuleConfig
from harness.foundation.exceptions import (
    ArchitectureViolationError,
    ConfigurationError,
)
from harness.foundation.types import Severity
from harness.rules.anti_cheat_rule import AntiCheatRule
from harness.rules.budget_rule import FunctionBudgetRule, ModuleBudgetRule
from harness.rules.cleanliness_rule import CleanlinessRule, DocstringRule, PureInitRule
from harness.rules.engine import (
    ModuleContext,
    ProjectContext,
    RuleEngine,
    build_project_context,
)
from harness.rules.fail_fast_rule import FailFastRule
from harness.rules.layering_rule import (
    CycleDetectionRule,
    LayeringRule,
    PrimitivesRule,
    PrivateSymbolRule,
)
from harness.rules.ratchet import RatchetEngine, ratchet
from harness.rules.test_contract_rule import TestContractRule


def _create_module_context(
    rel_path: str,
    module_name: str,
    code: str,
    is_pkg: bool = False,
) -> ModuleContext:
    """Helper to build a ModuleContext from code string."""
    tree = ast.parse(code, filename=rel_path)
    lines = code.count("\n") + (0 if code.endswith("\n") else 1)
    from harness.ast.standard_parser import StandardAstParser

    tokens = tuple(StandardAstParser().get_tokens_from_source(code))
    return ModuleContext(
        rel_path=rel_path,
        module_name=module_name,
        is_pkg=is_pkg,
        tree=tree,
        lines=lines,
        raw_code=code,
        tokens=tokens,
    )


def _create_project_context(modules: dict[str, ModuleContext]) -> ProjectContext:
    """Helper to build a ProjectContext from a dict of modules."""
    return ProjectContext(
        root_path=Path(__file__).resolve().parents[2],
        modules=modules,
        config=RuleConfig(),
    )


class TestLayeringRule:
    """Test L0~L6 monodirectional layering and peer isolation rules."""

    def test_unidirectional_layering_passes(self) -> None:
        """L1 module importing L0 module passes cleanly."""
        m0 = _create_module_context(
            "harness/foundation/types.py",
            "harness.foundation.types",
            "class Dummy:\n    pass\n",
        )
        m1 = _create_module_context(
            "harness/config/schema.py",
            "harness.config.schema",
            "from harness.foundation.types import Dummy\n",
        )
        ctx = _create_project_context(
            {"harness.foundation.types": m0, "harness.config.schema": m1}
        )

        rule = LayeringRule()
        violations = rule.check(ctx)
        assert len(violations) == 0

    def test_reverse_layer_import_detected(self) -> None:
        """L0 module importing L1 or L2 raises Severity.ERROR violation."""
        m0 = _create_module_context(
            "harness/foundation/types.py",
            "harness.foundation.types",
            "from harness.rules.engine import RuleEngine\n",
        )
        ctx = _create_project_context({"harness.foundation.types": m0})

        rule = LayeringRule()
        violations = rule.check(ctx)
        assert len(violations) == 1
        assert violations[0].severity == Severity.ERROR
        assert "Reverse layer import" in violations[0].message

    def test_type_checking_import_ignored(self) -> None:
        """Imports inside 'if TYPE_CHECKING:' do not trigger runtime layering violations."""
        code = (
            "from typing import TYPE_CHECKING\n"
            "if TYPE_CHECKING:\n"
            "    from harness.rules.engine import RuleEngine\n"
        )
        m0 = _create_module_context(
            "harness/foundation/types.py", "harness.foundation.types", code
        )
        ctx = _create_project_context({"harness.foundation.types": m0})

        rule = LayeringRule()
        violations = rule.check(ctx)
        assert len(violations) == 0

    def test_layer1_peer_isolation_ast_importing_config(self) -> None:
        """L1 AST parser importing L1 Config violates peer isolation."""
        code = "from harness.config.schema import RuleConfig\n"
        m_ast = _create_module_context(
            "harness/ast/custom.py", "harness.ast.custom", code
        )
        ctx = _create_project_context({"harness.ast.custom": m_ast})

        rule = LayeringRule()
        violations = rule.check(ctx)
        assert len(violations) == 1
        assert "Layer 1 peer isolation violation" in violations[0].message


class TestCycleDetectionRule:
    """Test cyclic dependency detection using Tarjan's SCC algorithm."""

    def test_acyclic_graph_passes(self) -> None:
        """DAG with no cycles produces zero violations."""
        m_a = _create_module_context("harness/a.py", "harness.a", "import harness.b\n")
        m_b = _create_module_context("harness/b.py", "harness.b", "import harness.c\n")
        m_c = _create_module_context("harness/c.py", "harness.c", "x = 1\n")
        ctx = _create_project_context(
            {"harness.a": m_a, "harness.b": m_b, "harness.c": m_c}
        )

        rule = CycleDetectionRule()
        violations = rule.check(ctx)
        assert len(violations) == 0

    def test_direct_two_module_cycle_detected(self) -> None:
        """A <-> B mutual import cycle is detected."""
        m_a = _create_module_context("harness/a.py", "harness.a", "import harness.b\n")
        m_b = _create_module_context("harness/b.py", "harness.b", "import harness.a\n")
        ctx = _create_project_context({"harness.a": m_a, "harness.b": m_b})

        rule = CycleDetectionRule()
        violations = rule.check(ctx)
        assert len(violations) == 1
        assert violations[0].rule_name == "import_cycles"
        assert "Circular dependency cycle detected" in violations[0].message

    def test_transitive_three_module_cycle_detected(self) -> None:
        """A -> B -> C -> A cycle is detected."""
        m_a = _create_module_context("harness/a.py", "harness.a", "import harness.b\n")
        m_b = _create_module_context("harness/b.py", "harness.b", "import harness.c\n")
        m_c = _create_module_context("harness/c.py", "harness.c", "import harness.a\n")
        ctx = _create_project_context(
            {"harness.a": m_a, "harness.b": m_b, "harness.c": m_c}
        )

        rule = CycleDetectionRule()
        violations = rule.check(ctx)
        assert len(violations) == 1
        assert "Circular dependency cycle detected" in violations[0].message


class TestPrivateSymbolRule:
    """Test private symbol cross-module import and access restrictions."""

    def test_cross_module_private_import_detected(self) -> None:
        """Importing private symbol from another module raises violation."""
        code = "from harness.other import _internal_helper\n"
        m = _create_module_context("harness/caller.py", "harness.caller", code)
        ctx = _create_project_context({"harness.caller": m})

        rule = PrivateSymbolRule()
        violations = rule.check(ctx)
        assert len(violations) == 1
        assert "Cross-module private symbol import forbidden" in violations[0].message

    def test_cross_module_private_attribute_access_detected(self) -> None:
        """Accessing _private attribute on imported external module raises violation."""
        code = "import harness.other as other\nval = other._secret_flag\n"
        m = _create_module_context("harness/caller.py", "harness.caller", code)
        ctx = _create_project_context({"harness.caller": m})

        rule = PrivateSymbolRule()
        violations = rule.check(ctx)
        assert len(violations) == 1
        assert (
            "Cross-module private attribute access forbidden" in violations[0].message
        )

    def test_internal_private_access_allowed(self) -> None:
        """Internal access on self, cls, or local variables is allowed."""
        code = (
            "class Foo:\n"
            "    def __init__(self):\n"
            "        self._internal = 42\n"
            "    def bar(self):\n"
            "        return self._internal\n"
        )
        m = _create_module_context("harness/caller.py", "harness.caller", code)
        ctx = _create_project_context({"harness.caller": m})

        rule = PrivateSymbolRule()
        violations = rule.check(ctx)
        assert len(violations) == 0


class TestPrimitivesRule:
    """Test primitive single entry point enforcement."""

    def test_atomic_io_in_atomic_io_module_allowed(self) -> None:
        """os.replace called inside harness/foundation/atomic_io.py passes."""
        code = "import os\nos.replace('a', 'b')\n"
        m = _create_module_context(
            "harness/foundation/atomic_io.py", "harness.foundation.atomic_io", code
        )
        ctx = _create_project_context({"harness.foundation.atomic_io": m})

        rule = PrimitivesRule()
        violations = rule.check(ctx)
        assert len(violations) == 0

    def test_atomic_io_outside_atomic_io_module_flagged(self) -> None:
        """os.replace called in high-level rule module raises violation."""
        code = "import os\nos.replace('a', 'b')\n"
        m = _create_module_context(
            "harness/rules/custom.py", "harness.rules.custom", code
        )
        ctx = _create_project_context({"harness.rules.custom": m})

        rule = PrimitivesRule()
        violations = rule.check(ctx)
        assert len(violations) == 1
        assert (
            "Direct atomic file operation 'os.replace' forbidden"
            in violations[0].message
        )

    def test_subprocess_in_disallowed_place_flagged(self) -> None:
        """subprocess.run called in non-CLI, non-test file raises violation."""
        code = "import subprocess\nsubprocess.run(['ls'])\n"
        m = _create_module_context("harness/ast/parser.py", "harness.ast.parser", code)
        ctx = _create_project_context({"harness.ast.parser": m})

        rule = PrimitivesRule()
        violations = rule.check(ctx)
        assert len(violations) == 1
        assert (
            "Direct subprocess call 'subprocess.run' forbidden" in violations[0].message
        )


class TestBudgetRules:
    """Test module and function physical line budget rules."""

    def test_module_budget_under_limit(self) -> None:
        """Module under warning limit produces zero violations."""
        code = "\n".join(f"x_{i} = {i}" for i in range(100))
        m = _create_module_context("harness/small.py", "harness.small", code)
        ctx = _create_project_context({"harness.small": m})

        rule = ModuleBudgetRule()
        violations = rule.check(ctx)
        assert len(violations) == 0

    def test_module_budget_warning_threshold(self) -> None:
        """Module between 601 and 800 lines produces Severity.WARNING."""
        code = "\n".join(f"x_{i} = {i}" for i in range(650))
        m = _create_module_context("harness/medium.py", "harness.medium", code)
        ctx = _create_project_context({"harness.medium": m})

        rule = ModuleBudgetRule()
        violations = rule.check(ctx)
        assert len(violations) == 1
        assert violations[0].severity == Severity.WARNING

    def test_module_budget_exceeds_max_limit(self) -> None:
        """Module > 800 lines produces Severity.ERROR."""
        code = "\n".join(f"x_{i} = {i}" for i in range(850))
        m = _create_module_context("harness/huge.py", "harness.huge", code)
        ctx = _create_project_context({"harness.huge": m})

        rule = ModuleBudgetRule()
        violations = rule.check(ctx)
        assert len(violations) == 1
        assert violations[0].severity == Severity.ERROR

    def test_function_budget_under_limit(self) -> None:
        """Function <= 100 lines passes cleanly."""
        body = "\n".join(f"    x_{i} = {i}" for i in range(30))
        code = f"def normal():\n{body}\n"
        m = _create_module_context("harness/normal_fn.py", "harness.normal_fn", code)
        ctx = _create_project_context({"harness.normal_fn": m})

        rule = FunctionBudgetRule()
        violations = rule.check(ctx)
        assert len(violations) == 0

    def test_function_budget_exceeds_limit(self) -> None:
        """Function > 100 lines produces Severity.ERROR."""
        body = "\n".join(f"    x_{i} = {i}" for i in range(110))
        code = f"def monster():\n{body}\n"
        m = _create_module_context("harness/monster_fn.py", "harness.monster_fn", code)
        ctx = _create_project_context({"harness.monster_fn": m})

        rule = FunctionBudgetRule()
        violations = rule.check(ctx)
        assert len(violations) == 1
        assert violations[0].severity == Severity.ERROR
        assert "exceeding the maximum budget of 100 lines" in violations[0].message


class TestCleanlinessRules:
    """Test junk drawer ban, pure __init__.py export, and docstring rules."""

    def test_junk_drawer_names_detected(self) -> None:
        """Modules or directories named utils, helpers, common, misc are rejected."""
        m1 = _create_module_context("harness/utils.py", "harness.utils", "x = 1\n")
        m2 = _create_module_context(
            "harness/helpers/math.py", "harness.helpers.math", "x = 1\n"
        )
        m3 = _create_module_context("harness/common.py", "harness.common", "x = 1\n")
        m4 = _create_module_context("harness/misc.py", "harness.misc", "x = 1\n")

        ctx = _create_project_context(
            {
                "harness.utils": m1,
                "harness.helpers.math": m2,
                "harness.common": m3,
                "harness.misc": m4,
            }
        )
        rule = CleanlinessRule()
        violations = rule.check(ctx)
        assert len(violations) == 4
        assert all("Junk-drawer module or directory" in v.message for v in violations)

    def test_pure_init_valid_exports_pass(self) -> None:
        """__init__.py with only docstrings, imports, __all__, and __version__ passes."""
        code = (
            '"""Public API package."""\n\n'
            "from harness.rules.engine import RuleEngine\n"
            '__version__ = "1.0.0"\n'
            '__all__ = ["RuleEngine"]\n'
        )
        m = _create_module_context(
            "harness/rules/__init__.py", "harness.rules", code, is_pkg=True
        )
        ctx = _create_project_context({"harness.rules": m})

        rule = PureInitRule()
        violations = rule.check(ctx)
        assert len(violations) == 0

    def test_pure_init_function_or_class_rejected(self) -> None:
        """__init__.py containing class or function definitions raises violation."""
        code = '"""Public API package."""\n\ndef helper_inside_init():\n    return 42\n'
        m = _create_module_context(
            "harness/rules/__init__.py", "harness.rules", code, is_pkg=True
        )
        ctx = _create_project_context({"harness.rules": m})

        rule = PureInitRule()
        violations = rule.check(ctx)
        assert len(violations) == 1
        assert "__init__.py must only export public API" in violations[0].message

    def test_mandatory_docstring_present_passes(self) -> None:
        """Module with first-sentence core responsibility passes."""
        code = '"""Defines core domain rules engine."""\n\nx = 1\n'
        m = _create_module_context("harness/ok.py", "harness.ok", code)
        ctx = _create_project_context({"harness.ok": m})

        rule = DocstringRule()
        violations = rule.check(ctx)
        assert len(violations) == 0

    def test_mandatory_docstring_missing_rejected(self) -> None:
        """Module without docstring raises violation."""
        code = "x = 1\n"
        m = _create_module_context("harness/bad.py", "harness.bad", code)
        ctx = _create_project_context({"harness.bad": m})

        rule = DocstringRule()
        violations = rule.check(ctx)
        assert len(violations) == 1
        assert "Module docstring missing or empty" in violations[0].message


class TestFailFastRule:
    """Test Fail-Fast rule: defensive getattr walling and blanket exception swallowing."""

    def test_defensive_getattr_detected(self) -> None:
        """getattr(self, '_private') walling raises violation."""
        code = (
            "class Foo:\n"
            "    def check(self):\n"
            "        return getattr(self, '_state', None)\n"
        )
        m = _create_module_context("harness/foo.py", "harness.foo", code)
        ctx = _create_project_context({"harness.foo": m})

        rule = FailFastRule()
        violations = rule.check(ctx)
        assert len(violations) == 1
        assert (
            "Defensive getattr walling on private attribute '_state'"
            in violations[0].message
        )

    def test_blanket_exception_swallowing_detected(self) -> None:
        """'except Exception: pass' silent swallowing raises violation."""
        code = "try:\n    risky_operation()\nexcept Exception:\n    pass\n"
        m = _create_module_context("harness/swallow.py", "harness.swallow", code)
        ctx = _create_project_context({"harness.swallow": m})

        rule = FailFastRule()
        violations = rule.check(ctx)
        assert len(violations) == 1
        assert "Silent exception swallowing detected" in violations[0].message

    def test_legitimate_reraise_passes(self) -> None:
        """Exception handler that re-raises passes cleanly."""
        code = (
            "try:\n"
            "    risky_operation()\n"
            "except Exception as exc:\n"
            "    raise RuntimeError('wrapped') from exc\n"
        )
        m = _create_module_context("harness/reraise.py", "harness.reraise", code)
        ctx = _create_project_context({"harness.reraise": m})

        rule = FailFastRule()
        violations = rule.check(ctx)
        assert len(violations) == 0


class TestAntiCheatRule:
    """Test anti-cheating compression detector."""

    @pytest.fixture
    def rule(self) -> AntiCheatRule:
        return AntiCheatRule()

    def test_semicolon_chaining_detected(self, rule: AntiCheatRule) -> None:
        """Semicolon chaining on a single line raises violation."""
        code = "a = 1; b = 2; c = 3\n"
        violations = rule.check_source(code)
        assert len(violations) == 1
        assert "semicolon chaining detected" in violations[0].message

    def test_semicolon_in_string_or_comment_ignored(self, rule: AntiCheatRule) -> None:
        """Semicolons inside strings or comments are not flagged."""
        code = "msg = 'hello; world'\n# another; comment\n"
        violations = rule.check_source(code)
        assert len(violations) == 0

    def test_nested_ternary_detected(self, rule: AntiCheatRule) -> None:
        """Nested ternary expressions are flagged."""
        code = "res = x if c1 else y if c2 else z\n"
        violations = rule.check_source(code)
        assert len(violations) == 1
        assert "nested ternary expression" in violations[0].message

    def test_single_line_compound_detected(self, rule: AntiCheatRule) -> None:
        """Compound statements on a single line are flagged."""
        code = "if ready: return 42\n"
        violations = rule.check_source(code)
        assert len(violations) == 1
        assert "single-line compound 'If' statement" in violations[0].message

    def test_single_line_try_detected(self, rule: AntiCheatRule) -> None:
        """Single-line try: statement is detected and flagged."""
        code = "try: do_work()\nexcept Exception:\n    pass\n"
        violations = rule.check_source(code)
        compound_v = [v for v in violations if "single_line_compound" in v.rule_name]
        assert len(compound_v) == 1
        assert "Try" in compound_v[0].message
        assert compound_v[0].lineno == 1

    def test_single_line_else_detected(self, rule: AntiCheatRule) -> None:
        """Single-line else: blocks across if, for, while, and try statements are flagged."""
        # 1. If-else
        code_if = "if cond:\n    do_work()\nelse: fallback()\n"
        violations_if = rule.check_source(code_if)
        compound_if = [
            v for v in violations_if if "single_line_compound" in v.rule_name
        ]
        assert len(compound_if) == 1
        assert "else" in compound_if[0].message.lower()
        assert compound_if[0].lineno == 3

        # 2. For-else
        code_for = "for x in items:\n    pass\nelse: handle_empty()\n"
        violations_for = rule.check_source(code_for)
        compound_for = [
            v for v in violations_for if "single_line_compound" in v.rule_name
        ]
        assert len(compound_for) == 1
        assert "else" in compound_for[0].message.lower()

        # 3. While-else
        code_while = "while active:\n    pass\nelse: finalize()\n"
        violations_while = rule.check_source(code_while)
        compound_while = [
            v for v in violations_while if "single_line_compound" in v.rule_name
        ]
        assert len(compound_while) == 1
        assert "else" in compound_while[0].message.lower()

    def test_single_line_finally_detected(self, rule: AntiCheatRule) -> None:
        """Single-line finally: block is detected and flagged."""
        code = "try:\n    do_work()\nfinally: cleanup()\n"
        violations = rule.check_source(code)
        compound_v = [v for v in violations if "single_line_compound" in v.rule_name]
        assert len(compound_v) == 1
        assert "finally" in compound_v[0].message.lower()
        assert compound_v[0].lineno == 3

    def test_multiline_try_else_finally_passes(self, rule: AntiCheatRule) -> None:
        """Properly formatted multi-line try/except/else/finally statements produce 0 violations."""
        code = (
            "try:\n"
            "    do_work()\n"
            "except ValueError:\n"
            "    recover()\n"
            "else:\n"
            "    handle_success()\n"
            "finally:\n"
            "    cleanup()\n"
        )
        violations = rule.check_source(code)
        compound_v = [v for v in violations if "single_line_compound" in v.rule_name]
        assert len(compound_v) == 0

    def test_monstrous_comprehension_detected(self, rule: AntiCheatRule) -> None:
        """Comprehension with >2 generators/filters is flagged."""
        code = "res = [x for a in range(10) for b in range(10) for x in range(10) if x > 1 if a > 1]\n"
        violations = rule.check_source(code)
        assert len(violations) == 1
        assert "monstrous ListComp" in violations[0].message


class TestRatchetAndEngine:
    """Test RatchetEngine baseline verification and RuleEngine execution."""

    def test_ratchet_zero_violations_clean_pass(self) -> None:
        """Zero actual violations and empty allowlist pass with ENTRY_CEILING = 0."""
        engine = RatchetEngine(entry_ceiling=0)
        state = engine.evaluate_all({}, {})
        assert state.current_violations == 0
        assert len(state.entries) == 0

    def test_ratchet_new_violation_rejected(self) -> None:
        """Unregistered violation causes ratchet failure."""
        engine = RatchetEngine(entry_ceiling=0)
        actual = {"layering": {"harness.a -> harness.b": 1}}
        allowed: dict[str, dict[str, int]] = {}

        state = engine.evaluate_all(actual, allowed)
        assert len(state.entries) > 0
        assert any("New unregistered violation" in err for err in state.entries)

    def test_ratchet_exceeded_baseline_rejected(self) -> None:
        """Actual count > baseline limit causes ratchet failure."""
        actual = {"mod.py": 5}
        allowed = {"mod.py": 3}
        errors = ratchet(actual, allowed, rule_name="budget")
        assert len(errors) == 1
        assert "Violation count exceeded baseline" in errors[0]

    def test_ratchet_decreased_demands_update(self) -> None:
        """Actual count < baseline limit demands allowlist update."""
        actual = {"mod.py": 2}
        allowed = {"mod.py": 5}
        errors = ratchet(actual, allowed, rule_name="budget")
        assert len(errors) == 1
        assert "Violation count decreased!" in errors[0]

    def test_ratchet_eliminated_demands_deletion(self) -> None:
        """Eliminated violation demands deletion from allowlist."""
        actual: dict[str, int] = {}
        allowed = {"old_mod.py": 1}
        errors = ratchet(actual, allowed, rule_name="layering")
        assert len(errors) == 1
        assert "Violation completely eliminated!" in errors[0]

    def test_ratchet_check_and_raise_fail_fast(self) -> None:
        """RatchetEngine.check_and_raise raises ArchitectureViolationError on error."""
        engine = RatchetEngine(entry_ceiling=0)
        actual = {"layering": {"bad_dep": 1}}
        with pytest.raises(ArchitectureViolationError) as exc_info:
            engine.check_and_raise(actual, {})
        assert exc_info.value.rule_name == "ratchet"

    def test_rule_engine_run_and_check_and_raise(self) -> None:
        """RuleEngine registers rules, executes checks, and raises on blocking violations."""
        engine = RuleEngine()
        engine.register_rules([PrivateSymbolRule(), LayeringRule()])

        bad_code = "from harness.other import _private_thing\n"
        m = _create_module_context("harness/violator.py", "harness.violator", bad_code)
        ctx = _create_project_context({"harness.violator": m})

        violations = engine.run(ctx)
        assert len(violations) > 0

        with pytest.raises(ArchitectureViolationError):
            engine.check_and_raise(ctx)

    def test_ratchet_limit_edge_cases(self) -> None:
        """ratchet() handles valid limit formats and converts invalid types to ConfigurationError."""
        # Standard int and string numeric
        assert ratchet("rule", {"k": 5}, {"k": 5}) == []
        assert ratchet("rule", {"k": 0}, {"k": 0}) == []
        assert ratchet("rule", {"k": 7}, {"k": "7"}) == []

        # Tuples of varying lengths
        assert ratchet("rule", {"k": 3}, {"k": (3,)}) == []
        assert ratchet("rule", {"k": 4}, {"k": (4, "phase1")}) == []
        assert ratchet("rule", {"k": 10}, {"k": (10, "phase2", "extra_annotation")}) == []

        # Empty tuple and empty list must raise ConfigurationError
        with pytest.raises(ConfigurationError) as exc_empty_tup:
            ratchet("rule", {"k": 1}, {"k": ()})
        assert "sequence cannot be empty" in str(exc_empty_tup.value)

        with pytest.raises(ConfigurationError) as exc_empty_lst:
            ratchet("rule", {"k": 1}, {"k": []})
        assert "sequence cannot be empty" in str(exc_empty_lst.value)

        # Booleans must raise ConfigurationError (not treated as 0 or 1)
        with pytest.raises(ConfigurationError) as exc_bool:
            ratchet("rule", {"k": 1}, {"k": True})
        assert "expected integer, got boolean" in str(exc_bool.value)

        # Negative limits must raise ConfigurationError
        with pytest.raises(ConfigurationError) as exc_neg:
            ratchet("rule", {"k": 1}, {"k": -1})
        assert "cannot be negative" in str(exc_neg.value)

        # Non-numeric string must raise ConfigurationError
        with pytest.raises(ConfigurationError) as exc_str:
            ratchet("rule", {"k": 1}, {"k": "not_a_number"})
        assert "expected integer" in str(exc_str.value)

    def test_ratchet_empty_tuple_raises_configuration_error(self) -> None:
        """ratchet() raises ConfigurationError when baseline entry has empty tuple ()."""
        actual = {"harness.module": 1}
        allowed = {"harness.module": ()}

        with pytest.raises(ConfigurationError) as exc_info:
            ratchet(actual, allowed, rule_name="layering")
        assert "sequence cannot be empty" in str(exc_info.value)

    def test_ratchet_engine_evaluate_all_empty_collections(self) -> None:
        """RatchetEngine.evaluate_all handles completely empty maps and zero ceilings."""
        engine = RatchetEngine(entry_ceiling=0)
        state = engine.evaluate_all(
            actual_by_rule={"budget": {}},
            allowed_by_rule={"budget": {}},
        )
        assert state.current_violations == 0
        assert len(state.entries) == 0


class TestScanBudgetAndNestedClosure:
    """Verify incomplete directory traversal fails fast and nested helpers retain local receiver bindings."""

    def test_scan_budget_exhaustion_raises_blocking_error_while_exact_fit_succeeds(
        self, tmp_path: Path
    ) -> None:
        """Exhausting max_scan_dirs with directories still queued raises ArchitectureViolationError."""
        (tmp_path / "pyproject.toml").write_text("[project]\nname='demo'\n", encoding="utf-8")
        pkg_a = tmp_path / "pkg_a"
        pkg_b = tmp_path / "pkg_b"
        pkg_a.mkdir()
        pkg_b.mkdir()
        (pkg_a / "mod_a.py").write_text('"""Module A."""\nx = 1\n', encoding="utf-8")
        (pkg_b / "mod_b.py").write_text('"""Module B."""\ny = 2\n', encoding="utf-8")

        with pytest.raises(ArchitectureViolationError) as exc_info:
            build_project_context(tmp_path, scan_dirs=(".",), max_scan_dirs=2)
        assert exc_info.value.rule_name == "scan_budget"
        assert exc_info.value.violations[0].severity == Severity.FATAL

        complete_ctx = build_project_context(tmp_path, scan_dirs=(".",), max_scan_dirs=3)
        assert set(complete_ctx.modules) == {"pkg_a.mod_a", "pkg_b.mod_b"}

    def test_nested_helper_closing_over_local_instance_retains_verified_receiver(self) -> None:
        """Called nested helper invoking checker.verify() passes while uncalled nested helper fails."""
        code_called = (
            '"""Nested closure check."""\n'
            "from app import run\n\n"
            "class Checker:\n"
            "    def verify(self, val):\n"
            "        assert val == 1\n\n"
            "def test_called_nested_closure():\n"
            "    checker = Checker()\n"
            "    def _check():\n"
            "        checker.verify(run())\n"
            "    _check()\n"
        )
        code_uncalled = (
            '"""Uncalled nested closure check."""\n'
            "from app import run\n\n"
            "class Checker:\n"
            "    def verify(self, val):\n"
            "        assert val == 1\n\n"
            "def test_uncalled_nested_closure():\n"
            "    checker = Checker()\n"
            "    run()\n"
            "    def _check():\n"
            "        checker.verify(1)\n"
        )
        rule = TestContractRule()
        m_ok = _create_module_context("tests/test_ok.py", "tests.test_ok", code_called)
        ctx_ok = ProjectContext(root_path=Path("."), modules={}, test_modules={"tests/test_ok.py": m_ok})
        assert [v for v in rule.check(ctx_ok) if v.rule_name == "test_vacuous_assertion"] == []

        m_bad = _create_module_context("tests/test_bad.py", "tests.test_bad", code_uncalled)
        ctx_bad = ProjectContext(root_path=Path("."), modules={}, test_modules={"tests/test_bad.py": m_bad})
        vacuous = [v for v in rule.check(ctx_bad) if v.rule_name == "test_vacuous_assertion"]
        assert len(vacuous) == 1
        assert "test_uncalled_nested_closure" in vacuous[0].message

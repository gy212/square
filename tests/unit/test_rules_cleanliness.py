"""Unit tests for L2 budget, cleanliness, fail-fast, and anti-cheat compression rules."""

import ast
from pathlib import Path

import pytest

from harness.ast.standard_parser import StandardAstParser
from harness.config.schema import RuleConfig
from harness.foundation.types import Severity
from harness.rules.anti_cheat_rule import AntiCheatRule
from harness.rules.budget_rule import FunctionBudgetRule, ModuleBudgetRule
from harness.rules.cleanliness_rule import (
    CleanlinessRule,
    DocstringRule,
    PureInitRule,
)
from harness.rules.engine import ModuleContext, ProjectContext
from harness.rules.fail_fast_rule import FailFastRule


def _create_module_context(
    rel_path: str,
    module_name: str,
    code: str,
    is_pkg: bool = False,
    is_test: bool = False,
) -> ModuleContext:
    """Build a ModuleContext from source code for isolated rule tests."""
    tree = ast.parse(code, filename=rel_path)
    lines = code.count("\n") + (0 if code.endswith("\n") else 1)
    tokens = tuple(StandardAstParser().get_tokens_from_source(code))
    return ModuleContext(
        rel_path=rel_path,
        module_name=module_name,
        is_pkg=is_pkg,
        tree=tree,
        lines=lines,
        raw_code=code,
        tokens=tokens,
        is_test=is_test,
    )


def _create_project_context(
    modules: dict[str, ModuleContext],
    config: RuleConfig | None = None,
) -> ProjectContext:
    """Build a ProjectContext from a dict of modules."""
    return ProjectContext(
        root_path=Path(__file__).resolve().parents[2],
        modules=modules,
        config=config or RuleConfig(),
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
        """Non-empty opening docstring passes regardless of conjunction wording."""
        samples = {
            "harness.ok": _create_module_context(
                "harness/ok.py", "harness.ok", '"""Defines core domain rules and engine."""\n\nx = 1\n'
            ),
            "harness.cn_conj": _create_module_context(
                "harness/cn_conj.py",
                "harness.cn_conj",
                '"""负责校验输入以及生成报告，兼顾边界处理。"""\n\nx = 1\n',
            ),
        }
        ctx = _create_project_context(samples)

        rule = DocstringRule()
        violations = rule.check(ctx)
        assert len(violations) == 0

    def test_mandatory_docstring_missing_or_blank_rejected(self) -> None:
        """Module without docstring or with whitespace-only docstring raises violation."""
        m_missing = _create_module_context("harness/bad.py", "harness.bad", "x = 1\n")
        m_blank = _create_module_context("harness/blank.py", "harness.blank", '"""   \n\t  """\nx = 1\n')
        ctx = _create_project_context({"harness.bad": m_missing, "harness.blank": m_blank})

        rule = DocstringRule()
        violations = rule.check(ctx)
        assert len(violations) == 2
        assert all("Module docstring missing or empty" in v.message for v in violations)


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
        """'except Exception: pass', Ellipsis (...), and bare 'return None' raise violations."""
        code = (
            "try:\n    risky_operation()\nexcept Exception:\n    pass\n"
            "try:\n    risky_operation()\nexcept Exception:\n    ...\n"
            "def f():\n    try:\n        risky_operation()\n    except Exception:\n        return None\n"
        )
        m = _create_module_context("harness/swallow.py", "harness.swallow", code)
        ctx = _create_project_context({"harness.swallow": m})

        violations = FailFastRule().check(ctx)
        assert len(violations) == 3
        assert all("Silent exception swallowing detected" in v.message for v in violations)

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

    def test_semicolon_chaining_and_exemptions(self, rule: AntiCheatRule) -> None:
        """Semicolons in code (chained or trailing) fail; strings, multiline SQL, regex, and comments pass."""
        assert len(rule.check_source("a = 1; b = 2; c = 3\n")) == 1
        trailing = rule.check_source("x = 1;\n")
        assert len(trailing) == 1 and "semicolon" in trailing[0].rule_name

        safe_code = (
            '"""\nSELECT * FROM users;\nDELETE FROM logs WHERE id = 1;\n"""\n'
            'import re\n'
            "msg = 'hello; world'\n"
            'pattern = re.compile(r";|\\s+")  # comment ; ignored\n'
        )
        assert rule.check_source(safe_code) == []

    def test_nested_ternary_levels_and_single_level_allowed(self, rule: AntiCheatRule) -> None:
        """Single-level ternary passes; depth >= 2 and condition-nested ternaries fail."""
        assert rule.check_source("x = 10 if condition else 20\n") == []
        for bad_expr in (
            "x = 1 if a else (2 if b else 3)\n",
            "x = 1 if a else 2 if b else 3 if c else 4\n",
            "x = 1 if a else 2 if b else 3 if c else 4 if d else 5\n",
            "x = 1 if (2 if b else 3) else 4\n",
        ):
            tv = [v for v in rule.check_source(bad_expr) if "nested_ternary" in v.rule_name]
            assert len(tv) >= 1

    def test_single_line_compound_variants_and_empty_stubs_allowed(
        self, rule: AntiCheatRule
    ) -> None:
        """All single-line compound statements fail while empty stubs (..., pass) pass."""
        bad_snippets = (
            ("if ready: return 42\n", "If"),
            ("for item in items: process(item)\n", "For"),
            ("while active: loop()\n", "While"),
            ("with lock: do_work()\n", "With"),
            ("def fast(): return True\n", "FunctionDef"),
            ("class Compact: x = 1\n", "ClassDef"),
            ("try:\n    risky()\nexcept ValueError: recover()\n", "except"),
            ("async def afunc(): return 1\nasync def r():\n    async for x in a: step(x)\n    async with l: step()\n", "async"),
        )
        for code, expected_kw in bad_snippets:
            cv = [v for v in rule.check_source(code) if "single_line_compound" in v.rule_name]
            assert len(cv) >= 1
            assert expected_kw.lower() in cv[0].message.lower()

        stubs_code = (
            "from typing import Protocol, overload\n"
            "class CustomError(Exception): pass\n"
            "class Proto(Protocol):\n"
            "    def run(self, x: int) -> str: ...\n"
            "@overload\n"
            "def f(x: int) -> int: ...\n"
        )
        assert [v for v in rule.check_source(stubs_code) if "single_line_compound" in v.rule_name] == []

    def test_single_line_try_else_finally_and_multiline_pass(
        self, rule: AntiCheatRule
    ) -> None:
        """Single-line try:/else:/finally: fail while multi-line try/except/else/finally pass."""
        for bad_code, kw, expected_line in (
            ("try: do_work()\nexcept Exception:\n    pass\n", "try", 1),
            ("if cond:\n    do_work()\nelse: fallback()\n", "else", 3),
            ("for x in items:\n    pass\nelse: handle_empty()\n", "else", 3),
            ("while active:\n    pass\nelse: finalize()\n", "else", 3),
            ("try:\n    do_work()\nfinally: cleanup()\n", "finally", 3),
        ):
            cv = [v for v in rule.check_source(bad_code) if "single_line_compound" in v.rule_name]
            assert len(cv) == 1 and kw in cv[0].message.lower() and cv[0].lineno == expected_line

        multiline_ok = (
            "try:\n    do_work()\nexcept ValueError:\n    recover()\n"
            "else:\n    handle_success()\nfinally:\n    cleanup()\n"
        )
        assert [v for v in rule.check_source(multiline_ok) if "single_line_compound" in v.rule_name] == []

    def test_monstrous_comprehension_clauses_and_forms(self, rule: AntiCheatRule) -> None:
        """Normal and expanded 3-clause comprehensions pass; >2 gen/filter, >3 clauses, or collapsed 3-clause fail."""
        assert rule.check_source("res = [x * 2 for x in items if x > 0]\n") == []
        expanded_3 = "res = [\n    x * y\n    for x in a\n    for y in b\n    if x > 0\n]\n"
        assert [v for v in rule.check_source(expanded_3) if "monstrous_comprehension" in v.rule_name] == []

        for bad_comp, msg_sub in (
            ("res = [x + y + z for x in a for y in b for z in c]\n", "3 generators"),
            ("res = [x for x in a if x > 0 if x < 100 if x % 2 == 0]\n", "3 filters"),
            ("res = [x * y for x in a for y in b if x > 0 if y > 0]\n", "4 total clauses"),
            ("res = [x * y for x in a for y in b if x > 0]\n", "collapsed onto single line"),
        ):
            cv = [v for v in rule.check_source(bad_comp) if "monstrous_comprehension" in v.rule_name]
            assert len(cv) == 1 and msg_sub in cv[0].message

        other_forms = (
            "d = {k: v for k in a for v in b for c in d_list}\n"
            "s = {x for x in a if x > 1 if x > 2 if x > 3}\n"
            "g = (x + y for x in a for y in b if x > 0)\n"
        )
        assert len([v for v in rule.check_source(other_forms) if "monstrous_comprehension" in v.rule_name]) == 3

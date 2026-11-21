"""Adversarial stress-testing suite for Milestone 2 AST guards & Dynamic Gate Engine."""

import ast
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from harness.ast import (
    IGNORED_SCAN_DIRS,
    is_excluded_path,
    is_ignored_dir_name,
    is_test_module,
)
from harness.ast.standard_parser import StandardAstParser
from harness.ast.tree_sitter_adapter import TreeSitterParser
from harness.foundation.exceptions import ArchitectureViolationError
from harness.rules.anti_cheat_rule import AntiCheatRule
from harness.rules.engine import ModuleContext, ProjectContext
from harness.rules.layering_rule import (
    CycleDetectionRule,
    LayeringRule,
    PrivateSymbolRule,
)
from harness.rules.ratchet import RatchetEngine, ratchet


# =============================================================================
# 1. AST Dual-Engine Stress Tests (harness/ast/)
# =============================================================================


class TestAstDualEngineAdversarial:
    """Stress-tests for StandardAstParser and TreeSitterParser resilience."""

    def setup_method(self):
        self.parser = StandardAstParser()

    def test_malformed_syntax_incomplete_def(self):
        code = "def unclosed_func(:\n    pass\n"
        res = self.parser.parse_source(code, filename="bad_def.py")
        assert not res.syntax_valid
        assert res.tree is None
        assert res.error_message is not None
        assert "line 1" in res.error_message

    def test_malformed_syntax_unclosed_paren(self):
        code = "x = [1, 2, 3"
        res = self.parser.parse_source(code)
        assert not res.syntax_valid
        assert res.tree is None

    def test_malformed_syntax_indentation_error(self):
        code = "def foo():\npass\n"
        res = self.parser.parse_source(code)
        assert not res.syntax_valid
        assert res.tree is None

    def test_tokenize_unterminated_triple_quote(self):
        code = '"""unterminated triple string'
        # Tokenizer should not raise uncaught exception
        tokens = self.parser.get_tokens_from_source(code)
        assert isinstance(tokens, list)

    def test_tokenize_unterminated_single_quote(self):
        code = "x = 'unterminated"
        tokens = self.parser.get_tokens_from_source(code)
        assert isinstance(tokens, list)

    def test_empty_string_and_whitespace(self):
        for raw in ["", "   ", "\n\n\n", "\t \t\n"]:
            res = self.parser.parse_source(raw)
            assert res.syntax_valid
            assert res.tree is not None
            assert len(res.tree.body) == 0

    def test_line_counting_exactness(self):
        assert self.parser.count_physical_lines("") == 0
        assert self.parser.count_physical_lines("a") == 1
        assert self.parser.count_physical_lines("a\n") == 1
        assert self.parser.count_physical_lines("a\nb") == 2
        assert self.parser.count_physical_lines("a\nb\n") == 2
        assert self.parser.count_physical_lines("\n\n\n") == 3

    def test_unicode_bom_file_reading(self, tmp_path):
        bom_file = tmp_path / "bom_test.py"
        # Write actual raw UTF-8 BOM bytes on disk
        raw_bytes = b"\xef\xbb\xbf# BOM comment\nx = 42\n"
        bom_file.write_bytes(raw_bytes)
        res = self.parser.parse_file(bom_file)
        assert res.syntax_valid
        assert res.tree is not None
        assert len(res.tree.body) == 1

    def test_unicode_bom_in_parse_source_behavior(self):
        # When parse_source receives raw string with leading U+FEFF, ast.parse fails
        code_with_feff = "\ufeff# BOM comment\nx = 42\n"
        res = self.parser.parse_source(code_with_feff)
        # Verify that without utf-8-sig decoding, U+FEFF is caught as syntax error
        assert not res.syntax_valid
        assert "U+FEFF" in (res.error_message or "")

    def test_exotic_unicode_characters_and_emojis(self):
        code = '# 🚀 Unicode comment: 日本語, العربية, \u200b\nx_变量 = "✨ magic"\n'
        res = self.parser.parse_source(code)
        assert res.syntax_valid
        tokens = self.parser.get_tokens_from_source(code)
        assert len(tokens) > 0

    def test_huge_file_stress(self):
        # 5,000 lines of simple assignments
        lines = [f"var_{i} = {i}" for i in range(5000)]
        code = "\n".join(lines) + "\n"
        res = self.parser.parse_source(code)
        assert res.syntax_valid
        assert res.lines == 5000
        assert len(res.tree.body) == 5000

    def test_deeply_nested_expressions(self):
        # 100 levels of nested parentheses
        nested = "(" * 100 + "42" + ")" * 100
        res = self.parser.parse_source(f"x = {nested}\n")
        assert res.syntax_valid
        assert res.tree is not None

    def test_exotic_comments_mimicking_code(self):
        code = (
            "# def fake_func(): pass; x = 1\n"
            "# class FakeClass:\n"
            "#     from os import system\n"
            "actual_var = 10\n"
        )
        res = self.parser.parse_source(code)
        assert res.syntax_valid
        defs = self.parser.extract_definitions(res.tree)
        assert len(defs) == 0  # No fake defs in comments
        imports = self.parser.extract_imports(res.tree)
        assert len(imports) == 0  # No fake imports in comments

    def test_tree_sitter_adapter_graceful_fallback_when_modules_missing(self):
        with patch.dict(sys.modules, {"tree_sitter": None, "tree_sitter_python": None}):
            ts = TreeSitterParser()
            assert not ts.is_available()
            res = ts.parse_source("x = 10\n")
            assert res.syntax_valid
            assert res.tree is not None
            assert len(res.tree.body) == 1

    def test_tree_sitter_adapter_fallback_on_runtime_parse_exception(self):
        ts = TreeSitterParser()
        # Force simulate available tree-sitter parser that raises error during parse
        mock_parser = MagicMock()
        mock_parser.parse.side_effect = RuntimeError(
            "Simulated C-level crash in tree-sitter"
        )
        ts._available = True
        ts._parser = mock_parser

        res = ts.parse_source("x = 99\n")
        # Must fall back gracefully to standard parser without crashing!
        assert res.syntax_valid
        assert res.tree is not None
        assert len(res.tree.body) == 1

    def test_tree_sitter_file_read_nonexistent(self):
        ts = TreeSitterParser()
        res = ts.parse_file("/nonexistent/path/never_existed_xyz.py")
        assert not res.syntax_valid
        assert "File read failure" in (res.error_message or "")

    def test_anti_cheating_scoped_qualname_symbols(self):
        code = (
            "top = 1; top2 = 2\n"
            "def helper_fn():\n"
            "    a = 1; b = 2\n"
            "class Worker:\n"
            "    def run(self):\n"
            "        def inner():\n"
            "            x = 1; y = 2\n"
            "        u = 1; v = 2\n"
            "    def pick(self, a, b):\n"
            "        return 1 if a else (2 if b else 3)\n"
            "    def step(self):\n"
            "        if True: return 1\n"
            "def fast(): return True\n"
        )
        violations = self.parser.detect_anti_cheating_source(code, rel_path="pkg/mod.py")
        pairs = {(v.rule_name, v.symbol) for v in violations}
        expected = {
            ("anti_cheat_compression.semicolon_chaining", "semicolon_chaining@<module>"),
            ("anti_cheat_compression.semicolon_chaining", "semicolon_chaining@helper_fn"),
            ("anti_cheat_compression.semicolon_chaining", "semicolon_chaining@Worker.run.<locals>.inner"),
            ("anti_cheat_compression.semicolon_chaining", "semicolon_chaining@Worker.run"),
            ("anti_cheat_compression.nested_ternary", "nested_ternary@Worker.pick"),
            ("anti_cheat_compression.single_line_compound", "single_line_compound@Worker.step"),
            ("anti_cheat_compression.single_line_compound", "single_line_compound@fast"),
        }
        assert expected <= pairs

    def test_module_classifier_ssot_and_trailing_slash_excludes(self):
        assert "migrations" in IGNORED_SCAN_DIRS
        assert is_ignored_dir_name("migrations")
        assert is_ignored_dir_name(".venv_ci")
        assert is_ignored_dir_name("pkg.egg-info")
        assert not is_ignored_dir_name("src")

        prod_tree = ast.parse("class Rule:\n    pass\n")
        test_tree = ast.parse("def test_behavior():\n    assert True\n")
        assert not is_test_module(("harness", "rules", "test_contract_rule.py"), prod_tree)
        assert not is_test_module(("pkg", "ab_test.py"), prod_tree)
        assert is_test_module(("pkg", "ab_test.py"), test_tree)
        assert is_test_module(("tests", "helper.py"), prod_tree)
        assert is_test_module(("pkg", "conftest.py"), prod_tree)

        assert not is_excluded_path("gen_foo.py", ("gen*/",), is_dir=False)
        assert not is_excluded_path("pkg/gen_foo.py", ("gen*/",), is_dir=False)
        assert is_excluded_path("gen_dir", ("gen*/",), is_dir=True)
        assert is_excluded_path("pkg/gen_dir/mod.py", ("gen*/",), is_dir=False)
        assert not is_excluded_path("vendor", ("vendor/",), is_dir=False)
        assert is_excluded_path("vendor", ("vendor/",), is_dir=True)
        assert is_excluded_path("pkg/vendor/mod.py", ("vendor/",), is_dir=False)
        assert not is_excluded_path("src/gen_foo.py", ("src/gen*/",), is_dir=False)
        assert is_excluded_path("src/gen_out/mod.py", ("src/gen*/",), is_dir=False)
        assert is_excluded_path("pkg/api.pb.py", ("*.pb.py",), is_dir=False)


# =============================================================================
# 2. Anti-Cheating Compression Rule Stress Tests (anti_cheat_rule.py)
# =============================================================================


class TestAntiCheatRuleAdversarial:
    """Stress-tests for semicolon chaining, nested ternaries, single-line compounds, and comprehensions."""

    def setup_method(self):
        self.rule = AntiCheatRule()

    # --- Semicolon tests ---

    def test_semicolon_inside_single_and_double_quoted_strings_allowed(self):
        code_multiline = "msg = \"hello; world\"\nother = 'foo; bar; baz'\n"
        violations = self.rule.check_source(code_multiline)
        assert len(violations) == 0

    def test_semicolon_inside_triple_quoted_multiline_string_allowed(self):
        code = '''
"""
SQL script:
SELECT * FROM users;
DELETE FROM logs WHERE id = 1;
"""
x = 1
'''
        violations = self.rule.check_source(code)
        assert len(violations) == 0

    def test_semicolon_inside_regex_and_comments_allowed(self):
        code = """
import re
pattern = re.compile(r";|\\s+")  # note: semicolon ; should be ignored!
# Another comment with ; semicolons ; here
value = 42
"""
        violations = self.rule.check_source(code)
        assert len(violations) == 0

    def test_semicolon_chaining_caught_on_single_line(self):
        code = "x = 1; y = 2"
        violations = self.rule.check_source(code)
        assert any("semicolon" in v.rule_name for v in violations)

    def test_multiple_semicolons_chaining_caught(self):
        code = "a = 1; b = 2; c = 3"
        violations = self.rule.check_source(code)
        semi_v = [v for v in violations if "semicolon" in v.rule_name]
        assert len(semi_v) == 1  # 1 violation reported for that line

    def test_trailing_semicolon_caught(self):
        code = "x = 1;\n"
        violations = self.rule.check_source(code)
        semi_v = [v for v in violations if "semicolon" in v.rule_name]
        assert len(semi_v) == 1

    # --- Nested Ternary tests ---

    def test_single_level_ternary_allowed(self):
        code = "x = 10 if condition else 20\n"
        violations = self.rule.check_source(code)
        ternary_v = [v for v in violations if "nested_ternary" in v.rule_name]
        assert len(ternary_v) == 0

    def test_nested_ternary_depth_2_caught(self):
        code = "x = 1 if a else (2 if b else 3)\n"
        violations = self.rule.check_source(code)
        ternary_v = [v for v in violations if "nested_ternary" in v.rule_name]
        assert len(ternary_v) == 1
        assert "depth 2" in ternary_v[0].message

    def test_nested_ternary_depth_3_caught(self):
        code = "x = 1 if a else 2 if b else 3 if c else 4\n"
        violations = self.rule.check_source(code)
        ternary_v = [v for v in violations if "nested_ternary" in v.rule_name]
        assert len(ternary_v) >= 1
        assert any("depth 3" in v.message or "depth" in v.message for v in ternary_v)

    def test_nested_ternary_depth_4_caught(self):
        code = "x = 1 if a else 2 if b else 3 if c else 4 if d else 5\n"
        violations = self.rule.check_source(code)
        ternary_v = [v for v in violations if "nested_ternary" in v.rule_name]
        assert len(ternary_v) >= 1

    def test_nested_ternary_depth_5_caught(self):
        code = "x = 1 if a else 2 if b else 3 if c else 4 if d else 5 if e else 6\n"
        violations = self.rule.check_source(code)
        ternary_v = [v for v in violations if "nested_ternary" in v.rule_name]
        assert len(ternary_v) >= 1

    def test_nested_ternary_in_condition_expression_caught(self):
        code = "x = 1 if (2 if b else 3) else 4\n"
        violations = self.rule.check_source(code)
        ternary_v = [v for v in violations if "nested_ternary" in v.rule_name]
        assert len(ternary_v) == 1

    # --- Single-line compound statements ---

    def test_single_line_if_caught(self):
        code = "if ready: start()\n"
        violations = self.rule.check_source(code)
        compound_v = [v for v in violations if "single_line_compound" in v.rule_name]
        assert len(compound_v) == 1
        assert "If" in compound_v[0].message

    def test_single_line_for_caught(self):
        code = "for item in items: process(item)\n"
        violations = self.rule.check_source(code)
        compound_v = [v for v in violations if "single_line_compound" in v.rule_name]
        assert len(compound_v) == 1
        assert "For" in compound_v[0].message

    def test_single_line_while_caught(self):
        code = "while active: loop()\n"
        violations = self.rule.check_source(code)
        compound_v = [v for v in violations if "single_line_compound" in v.rule_name]
        assert len(compound_v) == 1
        assert "While" in compound_v[0].message

    def test_single_line_with_caught(self):
        code = "with lock: do_work()\n"
        violations = self.rule.check_source(code)
        compound_v = [v for v in violations if "single_line_compound" in v.rule_name]
        assert len(compound_v) == 1
        assert "With" in compound_v[0].message

    def test_single_line_def_caught(self):
        code = "def fast(): return True\n"
        violations = self.rule.check_source(code)
        compound_v = [v for v in violations if "single_line_compound" in v.rule_name]
        assert len(compound_v) == 1
        assert "FunctionDef" in compound_v[0].message

    def test_single_line_class_caught(self):
        code = "class Compact: x = 1\n"
        violations = self.rule.check_source(code)
        compound_v = [v for v in violations if "single_line_compound" in v.rule_name]
        assert len(compound_v) == 1
        assert "ClassDef" in compound_v[0].message

    def test_single_line_empty_stubs_allowed(self):
        code = (
            "from typing import Protocol, overload\n"
            "class CustomError(Exception): pass\n"
            "class Proto(Protocol):\n"
            "    def run(self, x: int) -> str: ...\n"
            "@overload\n"
            "def f(x: int) -> int: ...\n"
        )
        violations = self.rule.check_source(code)
        compound_v = [v for v in violations if "single_line_compound" in v.rule_name]
        assert len(compound_v) == 0

    def test_single_line_except_caught(self):
        code = "try:\n    risky()\nexcept ValueError: recover()\n"
        violations = self.rule.check_source(code)
        compound_v = [v for v in violations if "single_line_compound" in v.rule_name]
        assert len(compound_v) == 1
        assert "except" in compound_v[0].message

    def test_single_line_async_compounds_caught(self):
        code = (
            "async def afunc(): return 1\n"
            "async def runner():\n"
            "    async for x in aiter(): step(x)\n"
            "    async with alock: step()\n"
        )
        violations = self.rule.check_source(code)
        compound_v = [v for v in violations if "single_line_compound" in v.rule_name]
        assert len(compound_v) == 3

    # --- Monstrous Comprehensions ---

    def test_normal_comprehension_allowed(self):
        code = "res = [x * 2 for x in items if x > 0]\n"
        violations = self.rule.check_source(code)
        comp_v = [v for v in violations if "monstrous_comprehension" in v.rule_name]
        assert len(comp_v) == 0

    def test_three_generators_comprehension_caught(self):
        code = "res = [x + y + z for x in a for y in b for z in c]\n"
        violations = self.rule.check_source(code)
        comp_v = [v for v in violations if "monstrous_comprehension" in v.rule_name]
        assert len(comp_v) == 1
        assert "3 generators" in comp_v[0].message

    def test_three_filters_comprehension_caught(self):
        code = "res = [x for x in a if x > 0 if x < 100 if x % 2 == 0]\n"
        violations = self.rule.check_source(code)
        comp_v = [v for v in violations if "monstrous_comprehension" in v.rule_name]
        assert len(comp_v) == 1
        assert "3 filters" in comp_v[0].message

    def test_two_generators_two_filters_four_clauses_caught(self):
        code = "res = [x * y for x in a for y in b if x > 0 if y > 0]\n"
        violations = self.rule.check_source(code)
        comp_v = [v for v in violations if "monstrous_comprehension" in v.rule_name]
        assert len(comp_v) == 1
        assert "4 total clauses" in comp_v[0].message

    def test_three_clauses_collapsed_single_line_caught(self):
        code = "res = [x * y for x in a for y in b if x > 0]\n"
        violations = self.rule.check_source(code)
        comp_v = [v for v in violations if "monstrous_comprehension" in v.rule_name]
        assert len(comp_v) == 1
        assert "collapsed onto single line" in comp_v[0].message

    def test_three_clauses_expanded_multiline_allowed(self):
        code = """res = [
    x * y
    for x in a
    for y in b
    if x > 0
]
"""
        violations = self.rule.check_source(code)
        comp_v = [v for v in violations if "monstrous_comprehension" in v.rule_name]
        # Total clauses = 3 (not > 3), generators = 2 (not > 2), filters = 1 (not > 2), span > 1.
        # Should be ALLOWED!
        assert len(comp_v) == 0

    def test_monstrous_comprehensions_across_dict_set_genexp(self):
        code = """
d = {k: v for k in a for v in b for c in d_list}
s = {x for x in a if x > 1 if x > 2 if x > 3}
g = (x + y for x in a for y in b if x > 0)
"""
        violations = self.rule.check_source(code)
        comp_v = [v for v in violations if "monstrous_comprehension" in v.rule_name]
        assert len(comp_v) == 3


# =============================================================================
# 3. Layering & Cycle Detection Stress Tests (layering_rule.py)
# =============================================================================


class TestLayeringAndCyclesAdversarial:
    """Stress-tests for Tarjan cycles, monodirectional layering, and private symbols."""

    def _make_context(self, modules_dict: dict[str, str]) -> ProjectContext:
        parser = StandardAstParser()
        mod_ctxs = {}
        for mod_name, code in modules_dict.items():
            rel_path = mod_name.replace(".", "/") + ".py"
            res = parser.parse_source(code, filename=rel_path, rel_path=rel_path)
            tokens = tuple(parser.get_tokens_from_source(code))
            mod_ctxs[mod_name] = ModuleContext(
                rel_path=rel_path,
                module_name=mod_name,
                is_pkg=mod_name.endswith(".__init__"),
                tree=res.tree,
                lines=res.lines,
                raw_code=code,
                tokens=tokens,
            )
        return ProjectContext(root_path=Path("/virtual"), modules=mod_ctxs)

    def test_dag_no_cycles_produces_zero_violations(self):
        # A -> B -> C -> D (DAG)
        mods = {
            "harness.a": "import harness.b\n",
            "harness.b": "import harness.c\n",
            "harness.c": "import harness.d\n",
            "harness.d": "x = 1\n",
        }
        ctx = self._make_context(mods)
        rule = CycleDetectionRule()
        violations = rule.check(ctx)
        assert len(violations) == 0

    def test_two_node_cycle_detected(self):
        # A -> B -> A
        mods = {
            "harness.a": "import harness.b\n",
            "harness.b": "import harness.a\n",
        }
        ctx = self._make_context(mods)
        rule = CycleDetectionRule()
        violations = rule.check(ctx)
        assert len(violations) == 1
        assert "Circular dependency cycle detected" in violations[0].message
        assert "harness.a" in violations[0].message
        assert "harness.b" in violations[0].message

    def test_five_node_hamiltonian_cycle_detected(self):
        # 1 -> 2 -> 3 -> 4 -> 5 -> 1
        mods = {
            "harness.node1": "import harness.node2\n",
            "harness.node2": "import harness.node3\n",
            "harness.node3": "import harness.node4\n",
            "harness.node4": "import harness.node5\n",
            "harness.node5": "import harness.node1\n",
        }
        ctx = self._make_context(mods)
        rule = CycleDetectionRule()
        violations = rule.check(ctx)
        assert len(violations) == 1
        msg = violations[0].message
        for i in range(1, 6):
            assert f"harness.node{i}" in msg

    def test_disconnected_components_with_multiple_cycles(self):
        # Component 1: A <-> B
        # Component 2: C <-> D
        # Component 3: E -> F (clean DAG)
        mods = {
            "harness.c1a": "import harness.c1b\n",
            "harness.c1b": "import harness.c1a\n",
            "harness.c2c": "import harness.c2d\n",
            "harness.c2d": "import harness.c2c\n",
            "harness.c3e": "import harness.c3f\n",
            "harness.c3f": "val = 1\n",
        }
        ctx = self._make_context(mods)
        rule = CycleDetectionRule()
        violations = rule.check(ctx)
        assert len(violations) == 2  # Exactly 2 SCC cycle violations

    def test_self_cycle_behavior(self):
        # Module imports itself: import harness.self_cycle
        mods = {
            "harness.self_cycle": "import harness.self_cycle\n",
        }
        ctx = self._make_context(mods)
        rule = CycleDetectionRule()
        violations = rule.check(ctx)
        # Empirical observation: target != mod_name skips self-cycles in CycleDetectionRule
        assert len(violations) == 0

    def test_reverse_layer_import_caught(self):
        # L0 foundation importing L2 rules
        mods = {
            "harness.foundation.types": "import harness.rules.engine\n",
            "harness.rules.engine": "x = 1\n",
        }
        ctx = self._make_context(mods)
        rule = LayeringRule()
        violations = rule.check(ctx)
        assert len(violations) == 1
        assert "Reverse layer import" in violations[0].message
        assert "L0" in violations[0].message
        assert "L2" in violations[0].message

    def test_layer1_peer_isolation_ast_importing_config_caught(self):
        # L1 ast importing L1 config
        mods = {
            "harness.ast.custom": "import harness.config.loader\n",
            "harness.config.loader": "y = 1\n",
        }
        ctx = self._make_context(mods)
        rule = LayeringRule()
        violations = rule.check(ctx)
        assert len(violations) == 1
        assert "Layer 1 peer isolation violation" in violations[0].message

    def test_type_checking_guarded_import_bypasses_layering(self):
        # L0 importing L2 inside `if TYPE_CHECKING:` is allowed for type annotations!
        mods = {
            "harness.foundation.types": (
                "from typing import TYPE_CHECKING\n"
                "if TYPE_CHECKING:\n"
                "    import harness.rules.engine\n"
            ),
            "harness.rules.engine": "x = 1\n",
        }
        ctx = self._make_context(mods)
        rule = LayeringRule()
        violations = rule.check(ctx)
        assert len(violations) == 0

    def test_private_symbol_cross_module_import_caught(self):
        mods = {
            "harness.consumer": "from harness.provider import _internal_func\n",
            "harness.provider": "def _internal_func(): pass\n",
        }
        ctx = self._make_context(mods)
        rule = PrivateSymbolRule()
        violations = rule.check(ctx)
        assert len(violations) == 1
        assert "Cross-module private symbol import forbidden" in violations[0].message

    def test_private_symbol_cross_module_aliased_import_caught(self):
        mods = {
            "harness.consumer": "from harness.provider import _secret as my_secret\n",
            "harness.provider": "_secret = 42\n",
        }
        ctx = self._make_context(mods)
        rule = PrivateSymbolRule()
        violations = rule.check(ctx)
        assert len(violations) == 1
        assert "_secret" in violations[0].message

    def test_private_attribute_access_on_imported_module_caught(self):
        mods = {
            "harness.consumer": (
                "import harness.provider as prov\nx = prov._internal_state\n"
            ),
            "harness.provider": "_internal_state = 10\n",
        }
        ctx = self._make_context(mods)
        rule = PrivateSymbolRule()
        violations = rule.check(ctx)
        assert len(violations) == 1
        assert (
            "Cross-module private attribute access forbidden" in violations[0].message
        )

    def test_self_private_attribute_access_allowed(self):
        mods = {
            "harness.module": (
                "class Foo:\n"
                "    def __init__(self):\n"
                "        self._private_val = 10\n"
                "    def read(self):\n"
                "        return self._private_val\n"
            )
        }
        ctx = self._make_context(mods)
        rule = PrivateSymbolRule()
        violations = rule.check(ctx)
        assert len(violations) == 0

    def test_dunder_symbols_allowed(self):
        mods = {
            "harness.consumer": "from harness.provider import __version__, __all__\n",
            "harness.provider": "__version__ = '1.0'\n__all__ = ['__version__']\n",
        }
        ctx = self._make_context(mods)
        rule = PrivateSymbolRule()
        violations = rule.check(ctx)
        assert len(violations) == 0


# =============================================================================
# 4. Ratchet Engine Stress Tests (ratchet.py)
# =============================================================================


class TestRatchetEngineAdversarial:
    """Stress-tests for RatchetEngine baseline locks, limits, and ceilings."""

    def test_ratchet_identical_counts_clean(self):
        actual = {"rule_a": 2, "rule_b": 0}
        allowed = {"rule_a": 2, "rule_b": 0}
        errors = ratchet(actual, allowed)
        assert len(errors) == 0

    def test_ratchet_regression_detected(self):
        actual = {"rule_a": 3}
        allowed = {"rule_a": 2}
        errors = ratchet(actual, allowed)
        assert len(errors) == 1
        assert "违规数量超过登记值" in errors[0]
        assert "actual: 3 > allowed: 2" in errors[0]

    def test_ratchet_improvement_detected(self):
        actual = {"rule_a": 1}
        allowed = {"rule_a": 2}
        errors = ratchet(actual, allowed)
        assert len(errors) == 1
        assert "违规数量减少" in errors[0]
        assert "actual: 1 < allowed: 2" in errors[0]

    def test_ratchet_new_unregistered_key_detected(self):
        actual = {"rule_a": 1, "rule_new": 1}
        allowed = {"rule_a": 1}
        errors = ratchet(actual, allowed)
        assert len(errors) == 1
        assert "新增违规" in errors[0]
        assert "rule_new" in errors[0]

    def test_ratchet_completely_eliminated_key_detected(self):
        actual = {}
        allowed = {"rule_old": 2}
        errors = ratchet(actual, allowed)
        assert len(errors) == 1
        assert "违规完全消除" in errors[0]
        assert "rule_old" in errors[0]

    def test_ratchet_tuple_limit_unpacking(self):
        actual = {"rule_a": 2}
        allowed = {"rule_a": (2, "phase1_temporary_debt")}
        errors = ratchet(actual, allowed)
        assert len(errors) == 0

    def test_ratchet_both_signatures_supported(self):
        # Signature 1: ratchet(actual, allowed, rule_name="foo")
        err1 = ratchet({"a": 2}, {"a": 1}, rule_name="foo")
        assert len(err1) == 1
        assert "[foo]" in err1[0]

        # Signature 2: ratchet("foo", actual, baseline)
        err2 = ratchet("foo", {"a": 2}, {"a": 1})
        assert len(err2) == 1
        assert "[foo]" in err2[0]

    def test_entry_ceiling_zero_enforcement_pass(self):
        engine = RatchetEngine(entry_ceiling=0)
        errors = engine.verify_ceiling([{}, {}])
        assert len(errors) == 0

    def test_entry_ceiling_zero_exceeded_error(self):
        engine = RatchetEngine(entry_ceiling=0)
        errors = engine.verify_ceiling([{"item1": 1}, {}])
        assert len(errors) == 1
        assert "exceeded ceiling (0)" in errors[0]

    def test_entry_ceiling_progress_lock_notification(self):
        # If ceiling is 3, but allowlist only has 1 item, demand lowering ceiling!
        engine = RatchetEngine(entry_ceiling=3)
        errors = engine.verify_ceiling([{"item1": 1}])
        assert len(errors) == 1
        assert "is below ceiling (3)" in errors[0]
        assert "Lower ENTRY_CEILING" in errors[0]

    def test_check_and_raise_raises_architecture_violation_error(self):
        engine = RatchetEngine(entry_ceiling=0)
        with pytest.raises(ArchitectureViolationError) as exc_info:
            engine.check_and_raise(
                actual_by_rule={"rule_x": {"file_a.py": 1}},
                allowed_by_rule={"rule_x": {}},
            )
        assert "Architecture ratchet failed" in str(exc_info.value)
        assert len(exc_info.value.violations) > 0


# =============================================================================
# 5. Dynamic Perception & Interception Stress Tests (classifier.py)
# =============================================================================


class TestDynamicPerceptionAdversarial:
    """Stress-tests for command classifier and fast-path router."""

    def test_purposeless_hash_interception(self):
        from harness.perception.classifier import CommandClassifier
        from harness.foundation.types import BadMotivationType

        clf = CommandClassifier()
        # Chained hash commands
        cmd = "git status && sha256sum file.py | md5sum"
        rule, mot, desc = clf.classify(cmd)
        assert rule == "purposeless_hash_check"
        assert mot == BadMotivationType.DEFENSIVE_ANXIETY

    def test_unconstrained_test_run_interception(self):
        from harness.perception.classifier import CommandClassifier

        clf = CommandClassifier()
        cmd = "pytest"
        rule, mot, desc = clf.classify(cmd)
        assert rule == "unconstrained_test_run"

        # Targeted test run allowed
        cmd_targeted = "pytest tests/unit/test_ast.py"
        rule2, mot2, desc2 = clf.classify(cmd_targeted)
        assert rule2 is None

    def test_fast_path_latency_sla(self):
        import time
        from harness.perception.router import TieredRouter, RouteAction

        router = TieredRouter()
        start = time.perf_counter()
        action = router.route(["docs/README.md"])
        elapsed_ms = (time.perf_counter() - start) * 1000

        assert action == RouteAction.FAST_PATH
        assert elapsed_ms < 10.0  # Must be strictly under 10ms!

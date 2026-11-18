"""Empirical verification of edge-case blind spots and evasion vectors in M2 rules."""

from pathlib import Path
import pytest

from harness.ast.standard_parser import StandardAstParser
from harness.rules.anti_cheat_rule import AntiCheatRule
from harness.rules.engine import ModuleContext, ProjectContext
from harness.rules.layering_rule import CycleDetectionRule, PrivateSymbolRule
from harness.rules.ratchet import ratchet


class TestM2AdversarialBlindSpots:
    """Empirically test documented evasion vectors and blind spots in M2 implementation."""

    def setup_method(self):
        self.parser = StandardAstParser()
        self.anti_cheat = AntiCheatRule()

    def test_semicolon_in_fstring_behavior(self):
        # Semicolon in text of f-string is ignored
        code_text = 's = f"{x}; {y}"\n'
        v_text = self.anti_cheat.check_source(code_text)
        assert len(v_text) == 0

        # Semicolon inside f-string expression is caught
        code_expr = 's = f"{x; y}"\n'
        v_expr = self.anti_cheat.check_source(code_expr)
        assert len(v_expr) == 1
        assert "semicolon" in v_expr[0].rule_name

    def test_single_line_try_finally_else_evasion(self):
        # 1. try: on single line is detected and flagged
        code_try = "try: do_work()\nexcept Exception:\n    pass\n"
        v_try = self.anti_cheat.check_source(code_try)
        compound_v_try = [v for v in v_try if "single_line_compound" in v.rule_name]
        assert len(compound_v_try) == 1
        assert "Try" in compound_v_try[0].message

        # 2. finally: on single line is detected and flagged
        code_finally = "try:\n    do_work()\nfinally: cleanup()\n"
        v_finally = self.anti_cheat.check_source(code_finally)
        compound_v_finally = [
            v for v in v_finally if "single_line_compound" in v.rule_name
        ]
        assert len(compound_v_finally) == 1
        assert "finally" in compound_v_finally[0].message.lower()

        # 3. else: on single line is detected and flagged
        code_else = "if cond:\n    do_work()\nelse: fallback()\n"
        v_else = self.anti_cheat.check_source(code_else)
        compound_v_else = [v for v in v_else if "single_line_compound" in v.rule_name]
        assert len(compound_v_else) == 1
        assert "else" in compound_v_else[0].message.lower()

    def test_cycle_detection_self_import_evasion(self):
        # When module imports itself, target == mod_name is filtered out
        code = "import harness.self_cycle\n"
        res = self.parser.parse_source(
            code, filename="harness/self_cycle.py", rel_path="harness/self_cycle.py"
        )
        ctx = ProjectContext(
            root_path=Path("/virtual"),
            modules={
                "harness.self_cycle": ModuleContext(
                    rel_path="harness/self_cycle.py",
                    module_name="harness.self_cycle",
                    is_pkg=False,
                    tree=res.tree,
                    lines=res.lines,
                    raw_code=code,
                )
            },
        )
        rule = CycleDetectionRule()
        violations = rule.check(ctx)
        # EMPIRICAL CONFIRMATION: Self-cycle produces 0 violations due to target != mod_name
        assert len(violations) == 0

    def test_private_symbol_nested_attribute_evasion(self):
        # Direct nested access 'harness.provider._secret' bypasses check because node.value is Attribute, not Name
        code_prov = "_secret = 42\n"
        code_cons = "import harness.provider\nx = harness.provider._secret\n"
        res_prov = self.parser.parse_source(
            code_prov, filename="harness/provider.py", rel_path="harness/provider.py"
        )
        res_cons = self.parser.parse_source(
            code_cons, filename="harness/consumer.py", rel_path="harness/consumer.py"
        )
        ctx = ProjectContext(
            root_path=Path("/virtual"),
            modules={
                "harness.provider": ModuleContext(
                    "harness/provider.py",
                    "harness.provider",
                    False,
                    res_prov.tree,
                    res_prov.lines,
                    code_prov,
                ),
                "harness.consumer": ModuleContext(
                    "harness/consumer.py",
                    "harness.consumer",
                    False,
                    res_cons.tree,
                    res_cons.lines,
                    code_cons,
                ),
            },
        )
        rule = PrivateSymbolRule()
        violations = rule.check(ctx)
        # EMPIRICAL CONFIRMATION: Nested attribute access is NOT detected
        assert len(violations) == 0

    def test_private_symbol_import_module_evasion(self):
        # 'import harness._internal' bypasses check because only ast.ImportFrom is checked for private symbols
        code_prov = "x = 1\n"
        code_cons = "import harness._internal\n"
        res_prov = self.parser.parse_source(
            code_prov, filename="harness/_internal.py", rel_path="harness/_internal.py"
        )
        res_cons = self.parser.parse_source(
            code_cons, filename="harness/consumer.py", rel_path="harness/consumer.py"
        )
        ctx = ProjectContext(
            root_path=Path("/virtual"),
            modules={
                "harness._internal": ModuleContext(
                    "harness/_internal.py",
                    "harness._internal",
                    False,
                    res_prov.tree,
                    res_prov.lines,
                    code_prov,
                ),
                "harness.consumer": ModuleContext(
                    "harness/consumer.py",
                    "harness.consumer",
                    False,
                    res_cons.tree,
                    res_cons.lines,
                    code_cons,
                ),
            },
        )
        rule = PrivateSymbolRule()
        violations = rule.check(ctx)
        # EMPIRICAL CONFIRMATION: Import of private module is NOT detected
        assert len(violations) == 0

    def test_ratchet_empty_tuple_crash(self):
        # When allowed limit is an empty tuple (), ratchet() raises ConfigurationError
        from harness.foundation.exceptions import ConfigurationError

        with pytest.raises(ConfigurationError) as exc_info:
            ratchet("layering", {"harness.module": 1}, {"harness.module": ()})
        assert "sequence cannot be empty" in str(exc_info.value)

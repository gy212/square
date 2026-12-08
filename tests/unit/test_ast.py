"""Unit tests for L1 AST dual-engine parsing adapters and token analysis interfaces."""

import ast
from pathlib import Path
import sys
from unittest.mock import MagicMock, patch

import pytest

from harness.ast import (
    IGNORED_SCAN_DIRS,
    is_excluded_path,
    is_ignored_dir_name,
    is_test_module,
)
from harness.ast.parser_base import BaseAstParser
from harness.ast.standard_parser import StandardAstParser
from harness.ast.tree_sitter_adapter import TreeSitterParser
from harness.foundation.types import AstParseResult, TokenInfo


class TestBaseAstParser:
    """Test abstract base class contracts and utility static methods."""

    def test_abstract_class_cannot_be_instantiated(self) -> None:
        """Instantiating BaseAstParser directly raises TypeError."""
        with pytest.raises(TypeError):
            BaseAstParser()  # type: ignore[abstract]

    def test_resolve_module_info(self, tmp_path: Path) -> None:
        """Module path resolution correctly extracts rel_path, module_name, and is_pkg."""
        pkg_dir = tmp_path / "foo" / "bar"
        pkg_dir.mkdir(parents=True)
        init_file = pkg_dir / "__init__.py"
        init_file.write_text("# init\n", encoding="utf-8")
        mod_file = pkg_dir / "baz.py"
        mod_file.write_text("# baz\n", encoding="utf-8")

        rel, mod, is_pkg = BaseAstParser.resolve_module_info(
            init_file, base_dir=tmp_path
        )
        assert rel == "foo/bar/__init__.py"
        assert mod == "foo.bar"
        assert is_pkg is True

        rel2, mod2, is_pkg2 = BaseAstParser.resolve_module_info(
            mod_file, base_dir=tmp_path
        )
        assert rel2 == "foo/bar/baz.py"
        assert mod2 == "foo.bar.baz"
        assert is_pkg2 is False

    def test_count_physical_lines(self) -> None:
        """Physical line counting accurately counts newlines."""
        assert BaseAstParser.count_physical_lines("") == 0
        assert BaseAstParser.count_physical_lines("line1") == 1
        assert BaseAstParser.count_physical_lines("line1\n") == 1
        assert BaseAstParser.count_physical_lines("line1\nline2") == 2
        assert BaseAstParser.count_physical_lines("line1\nline2\n") == 2
        assert BaseAstParser.count_physical_lines("line1\n\nline3\n") == 3


class TestStandardAstParser:
    """Test Python standard library AST and tokenize parser."""

    @pytest.fixture
    def parser(self) -> StandardAstParser:
        return StandardAstParser()

    def test_parse_valid_source(self, parser: StandardAstParser) -> None:
        """Valid Python source code returns syntax_valid=True and parsed AST tree."""
        code = "def add(x: int, y: int) -> int:\n    return x + y\n"
        result = parser.parse_source(
            code, filename="math_ops.py", rel_path="math_ops.py"
        )

        assert isinstance(result, AstParseResult)
        assert result.syntax_valid is True
        assert result.lines == 2
        assert result.tree is not None
        assert result.error_message is None
        assert result.rel_path == "math_ops.py"
        assert result.module_name == "math_ops"
        assert result.is_pkg is False

    def test_parse_syntax_error(self, parser: StandardAstParser) -> None:
        """Invalid Python source code produces syntax_valid=False without crashing."""
        code = "def broken(\n    return 42"
        result = parser.parse_source(code, filename="broken.py", rel_path="broken.py")

        assert isinstance(result, AstParseResult)
        assert result.syntax_valid is False
        assert result.tree is None
        assert result.error_message is not None
        assert "line" in result.error_message

    def test_parse_file_from_disk(
        self, parser: StandardAstParser, tmp_path: Path
    ) -> None:
        """Parsing source file on disk operates correctly."""
        file_path = tmp_path / "hello.py"
        file_path.write_text("x = 1\ny = 2\n", encoding="utf-8")

        result = parser.parse_file(file_path)
        assert result.syntax_valid is True
        assert result.lines == 2
        assert result.tree is not None

    def test_parse_nonexistent_file(
        self, parser: StandardAstParser, tmp_path: Path
    ) -> None:
        """Attempting to parse a nonexistent file sets syntax_valid=False gracefully."""
        bad_file = tmp_path / "does_not_exist.py"
        result = parser.parse_file(bad_file)
        assert result.syntax_valid is False
        assert result.tree is None
        assert "File read failure" in (result.error_message or "")

    def test_get_tokens_from_source(self, parser: StandardAstParser) -> None:
        """Tokenize source string returns list of TokenInfo objects."""
        code = "a = 1 + 2\n"
        tokens = parser.get_tokens_from_source(code)
        assert len(tokens) > 0
        assert all(isinstance(t, TokenInfo) for t in tokens)
        strings = [t.string for t in tokens]
        assert "a" in strings
        assert "=" in strings
        assert "+" in strings

    def test_get_tokens_from_file(
        self, parser: StandardAstParser, tmp_path: Path
    ) -> None:
        """Tokenize file on disk returns list of TokenInfo objects."""
        file_path = tmp_path / "sample.py"
        file_path.write_text("val = 'text'\n", encoding="utf-8")
        tokens = parser.get_tokens(file_path)
        assert len(tokens) > 0
        assert any(t.string == "'text'" for t in tokens)

    def test_is_available(self, parser: StandardAstParser) -> None:
        """StandardAstParser is always available."""
        assert parser.is_available() is True

    def test_extract_docstring(self, parser: StandardAstParser) -> None:
        """Docstring extractor properly extracts docstrings from module and functions."""
        code = '"""Module docstring."""\n\ndef foo():\n    """Function docstring."""\n    pass\n'
        result = parser.parse_source(code)
        assert StandardAstParser.extract_docstring(result.tree) == "Module docstring."
        defs = StandardAstParser.extract_definitions(result.tree)
        assert len(defs) == 1
        assert defs[0].docstring == "Function docstring."

    def test_extract_imports_with_type_checking(
        self, parser: StandardAstParser
    ) -> None:
        """Imports inside 'if TYPE_CHECKING:' are marked with type_only=True."""
        code = (
            "import os\n"
            "from typing import TYPE_CHECKING\n"
            "if TYPE_CHECKING:\n"
            "    import heavy_dependency\n"
            "    from models import HeavyModel\n"
            "from sys import platform\n"
        )
        result = parser.parse_source(code)
        imports = StandardAstParser.extract_imports(result.tree)

        by_mod = {imp.module: imp for imp in imports}
        assert "os" in by_mod
        assert by_mod["os"].type_only is False

        assert "heavy_dependency" in by_mod
        assert by_mod["heavy_dependency"].type_only is True

        assert "models" in by_mod
        assert by_mod["models"].type_only is True

        assert "sys" in by_mod
        assert by_mod["sys"].type_only is False

    def test_extract_definitions_hierarchical(self, parser: StandardAstParser) -> None:
        """Class and function extraction maintains qualified hierarchy and privacy flags."""
        code = (
            "class Outer:\n"
            "    def method(self):\n"
            "        def _inner_helper():\n"
            "            pass\n"
            "    def _private_method(self):\n"
            "        pass\n"
            "async def async_fetch():\n"
            "    pass\n"
        )
        result = parser.parse_source(code)
        defs = StandardAstParser.extract_definitions(result.tree)
        by_qualname = {d.qualname: d for d in defs}

        assert "Outer" in by_qualname
        assert by_qualname["Outer"].kind == "class"
        assert by_qualname["Outer"].is_private is False

        assert "Outer.method" in by_qualname
        assert by_qualname["Outer.method"].kind == "function"

        assert "Outer.method.<locals>._inner_helper" in by_qualname
        assert by_qualname["Outer.method.<locals>._inner_helper"].is_private is True

        assert "Outer._private_method" in by_qualname
        assert by_qualname["Outer._private_method"].is_private is True

        assert "async_fetch" in by_qualname
        assert by_qualname["async_fetch"].kind == "async_function"

    def test_malformed_syntax_and_unterminated_tokenizer_resilience(
        self, parser: StandardAstParser
    ) -> None:
        """Unclosed parens, indentation errors, and unterminated quotes fail cleanly without crashing."""
        for bad_code in ("x = [1, 2, 3", "def foo():\npass\n"):
            res = parser.parse_source(bad_code)
            assert res.syntax_valid is False
            assert res.tree is None

        for unclosed in ('"""unterminated triple string', "x = 'unterminated"):
            tokens = parser.get_tokens_from_source(unclosed)
            assert isinstance(tokens, list)

        for blank in ("", "   ", "\n\n\n", "\t \t\n"):
            res = parser.parse_source(blank)
            assert res.syntax_valid is True
            assert res.tree is not None
            assert len(res.tree.body) == 0

    def test_unicode_bom_exotic_chars_huge_nesting_and_comment_isolation(
        self, parser: StandardAstParser, tmp_path: Path
    ) -> None:
        """Handle UTF-8 BOM files vs U+FEFF strings, Unicode, large/deep inputs, and comment isolation."""
        bom_file = tmp_path / "bom_test.py"
        bom_file.write_bytes(b"\xef\xbb\xbf# BOM comment\nx = 42\n")
        bom_res = parser.parse_file(bom_file)
        assert bom_res.syntax_valid is True and len(bom_res.tree.body) == 1

        feff_res = parser.parse_source("\ufeff# BOM comment\nx = 42\n")
        assert feff_res.syntax_valid is False
        assert "U+FEFF" in (feff_res.error_message or "")

        emoji_res = parser.parse_source('# 🚀 Unicode: 日本語, العربية, \u200b\nx_变量 = "✨"\n')
        assert emoji_res.syntax_valid is True
        assert len(parser.get_tokens_from_source('x_变量 = "✨"\n')) > 0

        huge_code = "\n".join(f"var_{i} = {i}" for i in range(5000)) + "\n"
        huge_res = parser.parse_source(huge_code)
        assert huge_res.syntax_valid is True and huge_res.lines == 5000 and len(huge_res.tree.body) == 5000

        nested = "(" * 100 + "42" + ")" * 100
        assert parser.parse_source(f"x = {nested}\n").syntax_valid is True

        comment_code = (
            "# def fake_func(): pass; x = 1\n"
            "# class FakeClass:\n"
            "#     from os import system\n"
            "actual_var = 10\n"
        )
        comment_res = parser.parse_source(comment_code)
        assert comment_res.syntax_valid is True
        assert parser.extract_definitions(comment_res.tree) == []
        assert parser.extract_imports(comment_res.tree) == []

    def test_anti_cheating_scoped_qualname_symbols(
        self, parser: StandardAstParser
    ) -> None:
        """Anti-cheating source inspection records exact module, class, and nested local qualnames."""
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
        violations = parser.detect_anti_cheating_source(code, rel_path="pkg/mod.py")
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

    def test_module_classifier_ssot_and_trailing_slash_excludes(self) -> None:
        """Verify ignored directory classification, test module classification, and trailing-slash excludes."""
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


class TestTreeSitterParser:
    """Test TreeSitterParser fallback mechanisms and behavior."""

    def test_fallback_when_tree_sitter_not_installed(self) -> None:
        """When tree-sitter is missing, adapter falls back smoothly without crashing."""
        adapter = TreeSitterParser()
        assert adapter.is_available() is False

        code = "val = 42\n"
        res = adapter.parse_source(code, filename="test.py")
        assert res.syntax_valid is True
        assert res.lines == 1
        assert res.tree is not None

        tokens = adapter.get_tokens_from_source(code)
        assert len(tokens) > 0

    def test_parse_file_delegation_on_fallback(self, tmp_path: Path) -> None:
        """parse_file properly delegates to fallback parser when unavailable."""
        adapter = TreeSitterParser()
        f = tmp_path / "hello.py"
        f.write_text("msg = 'world'\n", encoding="utf-8")

        res = adapter.parse_file(f)
        assert res.syntax_valid is True
        assert res.lines == 1

    def test_mocked_available_tree_sitter(self) -> None:
        """When tree-sitter is present, parse_source invokes tree-sitter engine."""
        mock_fallback = MagicMock(spec=StandardAstParser)
        adapter = TreeSitterParser(fallback=mock_fallback)

        mock_parser = MagicMock()
        mock_tree = MagicMock()
        mock_tree.root_node.has_error = False
        mock_parser.parse.return_value = mock_tree

        adapter._parser = mock_parser
        adapter._available = True

        code = "a = 10\n"
        res = adapter.parse_source(code, filename="mocked.py")
        assert res.syntax_valid is True
        assert res.tree is mock_tree
        mock_parser.parse.assert_called_once_with(b"a = 10\n")
        mock_fallback.parse_source.assert_not_called()

    def test_tree_sitter_exception_falls_back(self) -> None:
        """Exception during tree-sitter parsing catches safely and falls back."""
        mock_fallback = StandardAstParser()
        adapter = TreeSitterParser(fallback=mock_fallback)

        mock_parser = MagicMock()
        mock_parser.parse.side_effect = RuntimeError("Parser crashed")
        adapter._parser = mock_parser
        adapter._available = True

        code = "x = 1\n"
        res = adapter.parse_source(code, filename="crash.py")
        assert res.syntax_valid is True
        assert res.lines == 1

    def test_tree_sitter_missing_modules_fallback_and_nonexistent_file(self) -> None:
        """Missing tree_sitter modules fall back cleanly, and nonexistent files fail gracefully."""
        with patch.dict(sys.modules, {"tree_sitter": None, "tree_sitter_python": None}):
            ts = TreeSitterParser()
            assert not ts.is_available()
            res = ts.parse_source("x = 10\n")
            assert res.syntax_valid is True and res.tree is not None and len(res.tree.body) == 1

        missing_res = TreeSitterParser().parse_file("/nonexistent/path/never_existed_xyz.py")
        assert not missing_res.syntax_valid
        assert "File read failure" in (missing_res.error_message or "")

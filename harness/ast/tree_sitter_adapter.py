"""Tree-sitter parser adapter with transparent fallback to StandardAstParser."""

import logging
from pathlib import Path
from typing import Any

from harness.ast.parser_base import BaseAstParser
from harness.ast.standard_parser import StandardAstParser
from harness.foundation.types import AstParseResult, TokenInfo, Violation

logger = logging.getLogger(__name__)


class TreeSitterParser(BaseAstParser):
    """Adapter for tree-sitter with zero-crash automatic fallback."""

    def __init__(self, fallback: BaseAstParser | None = None) -> None:
        self._fallback = fallback or StandardAstParser()
        self._available: bool = False
        self._parser: Any = None
        self._language: Any = None
        self._init_tree_sitter()

    def _init_tree_sitter(self) -> None:
        """Safely attempt to load tree-sitter and tree-sitter-python."""
        try:
            import tree_sitter_python  # type: ignore[import-untyped]
            from tree_sitter import Language, Parser  # type: ignore[import-untyped]

            self._language = Language(tree_sitter_python.language())
            self._parser = Parser(self._language)
            self._available = True
            logger.info("Tree-sitter Python parser successfully initialized.")
        except Exception as exc:
            logger.warning(
                "tree-sitter or tree-sitter-python unavailable (%s). "
                "Seamlessly falling back to StandardAstParser.",
                exc,
            )
            self._available = False
            self._parser = None

    def is_available(self) -> bool:
        """Return True only if tree-sitter is operational."""
        return self._available

    def parse_source(
        self,
        code: str,
        filename: str = "<string>",
        rel_path: str = "",
    ) -> AstParseResult:
        """Parse source via tree-sitter when available, falling back safely."""
        if not self._available or self._parser is None:
            return self._fallback.parse_source(
                code, filename=filename, rel_path=rel_path
            )

        try:
            tree = self._parser.parse(bytes(code, "utf8"))
            has_error = tree.root_node.has_error
            lines = self.count_physical_lines(code)
            return AstParseResult(
                rel_path=rel_path or filename,
                module_name="",
                is_pkg=False,
                lines=lines,
                raw_code=code,
                syntax_valid=not has_error,
                error_message="Tree-sitter syntax error" if has_error else None,
                tree=tree,
            )
        except Exception as exc:
            logger.warning(
                "Tree-sitter parsing failed (%s), falling back to standard parser.", exc
            )
            return self._fallback.parse_source(
                code, filename=filename, rel_path=rel_path
            )

    def parse_file(self, path: Path | str) -> AstParseResult:
        """Parse file via tree-sitter or fallback."""
        if not self._available:
            return self._fallback.parse_file(path)
        p = Path(path)
        try:
            code = p.read_text(encoding="utf-8-sig")
            return self.parse_source(code, filename=str(p), rel_path=p.as_posix())
        except Exception as exc:
            logger.warning(
                "Tree-sitter file read failed (%s), delegating to fallback.", exc
            )
            return self._fallback.parse_file(path)

    def get_tokens(self, path: Path | str) -> list[TokenInfo]:
        """Delegate token generation to fallback parser."""
        return self._fallback.get_tokens(path)

    def get_tokens_from_source(self, code: str) -> list[TokenInfo]:
        """Delegate token generation to fallback parser."""
        return self._fallback.get_tokens_from_source(code)

    def detect_anti_cheating(self, path: Path | str) -> list[Violation]:
        """Delegate anti-cheating analysis to fallback parser."""
        return self._fallback.detect_anti_cheating(path)

    def detect_anti_cheating_source(
        self, code: str, rel_path: str = ""
    ) -> list[Violation]:
        """Delegate anti-cheating analysis to fallback parser."""
        return self._fallback.detect_anti_cheating_source(code, rel_path=rel_path)
